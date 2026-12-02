"""Check six separately decoded payloads against a dynamic-rank oracle on every address window."""
from collections import Counter,defaultdict
from hashlib import sha256
import gzip
from math import lcm
import struct
import sys

from binary import HERE,KINDS,decode,encode,query
from build import inputs,load,save


def oracle_input(events):
    base=lcm(*(w for w,_ in events))
    return [(1<<j,base//w,ps) for j,(w,ps) in enumerate(events)]


def true_order(stored,mask):
    strength=Counter()
    priority={}
    for j,(bit,weight,ids) in enumerate(stored):
        if bit&mask:
            for i,p in enumerate(ids):
                strength[p]+=weight
                priority[p]=(-j,i)
    return sorted(strength,key=lambda p:(-strength[p],priority[p]))[:3]


def inspect_frames(data,meta,events):
    formats={}
    for name in KINDS:
        start,n=meta[name]
        frame=data[start:start+n]
        output=decode(frame)
        assert output["kind"]==name and output["widths"]==[d for d,_ in events]
        formats[name]=output
    raw,filtered,cohort=(formats[n] for n in KINDS)
    assert raw["rows"]==[ps for _,ps in events]
    included={p for d in cohort["groups"].values() for prefix in d.values() for _,p in prefix}
    assert filtered["rows"]==[[p for p in ps if p in included] for _,ps in events]
    all_files=set(p for _,ps in events for p in ps)
    # Verify original offsets and exact signatures from the source, independently of compile_memory.
    by_id={p:sum((1<<j) for j,(_,ps) in enumerate(events) if p in ps) for p in all_files}
    for sig,d in cohort["groups"].items():
        for j,(_,ps) in enumerate(events):
            expected=[(offset,p) for offset,p in enumerate(ps) if by_id[p]==sig][:3]
            assert expected==d.get(j,[])
    return formats,len(all_files)-len(included)


def edge_cases():
    cases=[[],[(257,[2**52-2,127,128,0,131071])],[(2,[17,23]),(7,[23,17,50]),(300,[50,17,23])],
           [(7,[4,3,2,1,7,9]),(12,[4,3,2,9,7,1]),(3,[8,5])],
           [(1+(j%8),[2**50+j]) for j in range(129)]]
    tests=0
    for e in cases:
        records={name:decode(encode(e,name)[0]) for name in KINDS}
        masks=range(1<<len(e)) if len(e)<=8 else [0,1,1<<(len(e)-1),0b111<<7,(1<<len(e))-1,(7<<64)|3]
        obs=oracle_input(e)
        for mask in masks:
            expected=true_order(obs,mask)
            for x in records.values():
                assert query(x,mask)==expected
                tests+=1
    return dict(cases=len(cases),comparisons=tests)


def verify(verify_only):
    bundle=gzip.decompress((HERE/"records.bin.gz").read_bytes())
    manifests=load(HERE/"manifest.json.gz")
    total=load(HERE/"results.json")
    assert sha256(bundle).hexdigest()==total["container_sha256"]
    directory={}
    last=0
    for row in manifests:
        key=(row["run"],row["scope"],row["session"],row["stop"])
        assert key not in directory
        directory[key]=row["frames"]
        for kind in KINDS:
            start,n=row["frames"][kind]
            assert start==last and n>0
            last+=n
    assert last==len(bundle)==total["plain_container"]
    counts=defaultdict(Counter)
    digests=defaultdict(sha256)
    for run,sid,history,points in inputs():
        versions,discarded=inspect_frames(bundle,directory[run,"session",sid,len(history)],history)
        c=counts[run]
        c["session_files_omitted"]+=discarded
        c["sessions_with_omissions"]+=bool(discarded)
        c["sessions"]+=1
        for stop,e in points:
            window,discarded=inspect_frames(bundle,directory[run,"window",sid,stop],e)
            c["window_files_omitted"]+=discarded
            c["windows_with_omissions"]+=bool(discarded)
            obs=oracle_input(e)
            c["windows"]+=1
            c["worlds"]+=1<<len(e)
            digest=digests[run]
            for mask in range(1<<len(e)):
                expected=true_order(obs,mask)
                shifted=mask<<(stop-len(e))
                for kind in KINDS:
                    assert query(window[kind],mask)==expected and query(versions[kind],shifted)==expected
                digest.update(bytes([len(expected)]))
                for p in expected:
                    digest.update(struct.pack("<Q",p))
    answer={run:dict(c,rank_comparisons=6*c["worlds"],rank_sha256=digests[run].hexdigest()) for run,c in counts.items()}
    save("audit.json",dict(real=answer,edge_cases=edge_cases()),verify_only)
    print(answer,flush=True)


if __name__=="__main__":
    verify("--verify" in sys.argv)
