"""Compare immutable per-event membership summaries for one-step updates of agent search graphs."""
import argparse
from collections import Counter
import hashlib
from pathlib import Path
import struct
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"append"))
from memory import ColdIndex, Event, insert, winner_state
from replay import load,write

METHODS=("plain","count","range","mod32","bloom32","sorted","adaptive","full_hot")


def varint(value):
    out=bytearray()
    while value>=128:
        out.append(128+(value&127))
        value>>=7
    out.append(value)
    return bytes(out)


def integers(raw):
    n=shift=0
    for b in raw:
        n|=(b&127)<<shift
        if b&128:
            shift+=7
        else:
            yield n
            n=shift=0
    assert shift==0


def bits(p,mode):
    if mode=="mod32":
        return 1<<(p%32)
    digest=hashlib.blake2b(varint(p),digest_size=8).digest()
    a,b=struct.unpack("<II",digest)
    return (1<<(a%32)) | (1<<(b%32))


def encode(addresses,mode):
    if mode=="plain":
        return b""
    n=len(addresses)
    assert 0<=n<=20 and n==len(set(addresses))
    if mode=="count" or not addresses:
        return bytes([n])
    if mode=="full_hot":
        return bytes([n])+b"".join(map(varint,addresses))
    ordered=sorted(addresses)
    if mode=="range":
        return bytes([n])+varint(ordered[0])+varint(ordered[-1]-ordered[0])
    deltas=b"".join(varint(p-q) for p,q in zip(ordered,[0]+ordered[:-1],strict=True))
    if mode=="sorted" or (mode=="adaptive" and len(deltas)<=4):
        return bytes([n])+deltas
    word=0
    for p in addresses:
        word|=bits(p,mode)
    return bytes([n+(128 if mode=="adaptive" else 0)])+word.to_bytes(4,"little")


def possible(mode,blob,retained,p):
    if mode=="plain":
        return True
    if (blob[0]&127)==retained:
        return False
    if mode=="count":
        return True
    if mode=="range":
        a,dist=integers(blob[1:])
        return a<=p<=a+dist
    if mode=="sorted" or (mode=="adaptive" and blob[0]<128):
        current=0
        for delta in integers(blob[1:]):
            current+=delta
            if current>=p:
                return current==p
        return False
    assert mode in ("adaptive","mod32","bloom32") and len(blob)==5
    pattern=bits(p,mode)
    return int.from_bytes(blob[1:],"little")&pattern==pattern


def full_payload(hot):
    return sum(len(encode(tuple(p for _,p in e.entries),"full_hot")) for e in hot)


def hot_payload(hot):
    # A shorter sequence restores its original local order by keeping source positions.
    return sum(1+sum(len(varint(pos))+len(varint(p)) for pos,p in e.entries) for e in hot)


def evaluate_case(raw,info,tally):
    events=tuple(Event.from_list(*ev) for ev in raw)
    old,new=events[:-1],events[-1]
    width=info["stats"]["width"]
    state=winner_state(old,width)
    truth=winner_state(events,width)
    expected_probes={p:ids for p,ids in info["probes"]}
    for m in METHODS:
        meter=tally.setdefault(m,Counter())
        disk=ColdIndex()
        for event in old:
            disk.add(event)
        # Directory creation has no access to the incoming event.
        descriptions={e.id:encode(tuple(p for _,p in e.entries),m) for e in old}
        actual={}
        def lookup(p,allowed):
            if any(e.id in allowed and possible(m,descriptions[e.id],len(e.entries),p) for e in state):
                result=disk.lookup(p,allowed)
                actual[p]=[ev for ev,_ in result]
                return result
            return []
        if m=="full_hot":
            reconstructed=tuple(Event.from_list(e.id,e.denominator,tuple(integers(descriptions[e.id][1:]))) for e in old)
            assert reconstructed==old and winner_state(reconstructed+(new,),width)==truth
            meter["hot_bytes"]+=full_payload(old)
        else:
            _,out=insert(state,new,width,lookup)
            assert out==truth
            assert set(actual).issubset(expected_probes)
            assert all(actual.get(p,[])==ids for p,ids in expected_probes.items())
            meter["hot_bytes"]+=hot_payload(state)+sum(map(len,descriptions.values()))
            meter["directory_bytes"]+=sum(map(len,descriptions.values()))
        meter["versions"]+=1
        meter["eligible_old_events"]+=len(old)
        meter["probes"]+=len(actual)
        meter["misses"]+=sum(not ids for ids in actual.values())
        meter["returned_edges"]+=sum(map(len,actual.values()))


def stress():
    checks=0
    import random
    rng=random.Random(680731)
    for _ in range(1200):
        n=rng.randrange(21)
        paths=rng.sample(range(1,11000),n)
        hot=set(rng.sample(paths,rng.randrange(n+1)))
        for m in METHODS[1:-1]:
            blob=encode(paths,m)
            for p in set(paths)-hot:
                assert possible(m,blob,len(hot),p)
                checks+=1
            if m=="adaptive":
                assert len(blob)==min(len(encode(paths,"sorted")),len(encode(paths,"bloom32")))
    return checks


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    cases=load(HERE.parent/"append/cases.json.gz")
    report={}
    for dataset,folder in (("Claude","claude"),("SWE","")):
        bank=load(HERE.parent/"event_retraction"/folder/"bank.json.gz")
        for idx,mode in enumerate(("fresh","retained")):
            key=dataset+"_"+mode
            rows={(trace,row[0]):row[idx+5] for trace,stream in bank.items() for row in stream}
            counters={}
            for info in cases[key]:
                if info["version"]:
                    evaluate_case(rows[info["trace"],info["step"]],info,counters)
            report[key]={m:dict(c) for m,c in counters.items()}
            print(key,[(m,s["probes"],s.get("directory_bytes",0),s["hot_bytes"]) for m,s in counters.items()])
    write(HERE/"results.json",dict(panels=report,synthetic_retained_complement_members_checked=stress()),args.verify)


if __name__=="__main__":
    main()
