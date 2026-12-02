"""Choose an address directory or the whole old event before the next observation arrives."""
import argparse
from collections import Counter
import random

from run import HERE,ColdIndex,Event,encode,insert,integers,load,possible,varint,winner_state,write


def layout(full,hot,mode):
    paths=tuple(p for _,p in full.entries)
    literal=encode(paths,"full_hot")
    packed=bytes([len(hot.entries)])+b"".join(varint(i)+varint(p) for i,p in hot.entries)
    detail=encode(paths,mode)
    if len(literal)<=len(packed)+len(detail):
        return bytes([128|literal[0]])+literal[1:]
    return packed+detail


def read_value(data,offset):
    n=shift=0
    while True:
        b=data[offset]
        offset+=1
        n|=(b&127)<<shift
        if b<128:
            return n,offset
        shift+=7


def decode(id_,den,blob):
    if blob[0]&128:
        ps=tuple(integers(blob[1:]))
        assert len(ps)==blob[0]-128
        return Event.from_list(id_,den,ps),None
    group=[]
    offset=1
    for _ in range(blob[0]):
        pos,offset=read_value(blob,offset)
        addr,offset=read_value(blob,offset)
        group.append((pos,addr))
    return Event(id_,den,tuple(group)),blob[offset:]


def experiment(old,new,width,mode):
    W=winner_state(old,width)
    payload=[layout(e,h,mode) for e,h in zip(old,W,strict=True)]
    decoded=[decode(e.id,e.denominator,blob) for e,blob in zip(old,payload,strict=True)]
    hot=winner_state(tuple(e for e,_ in decoded),width)
    assert hot==W
    cold=ColdIndex(record_queries=True)
    for e in old:
        cold.add(e)
    local_returns=0
    def lookup(p,allowed):
        nonlocal local_returns
        quick=[]
        candidates=set()
        for e,directory in decoded:
            if e.id not in allowed:
                continue
            if directory is None:
                quick.extend((e.id,pos) for pos,q in e.entries if q==p)
            elif possible(mode,directory,len(e.entries),p):
                candidates.add(e.id)
        local_returns+=len(quick)
        return quick+(cold.lookup(p,candidates) if candidates else [])
    _,formed=insert(hot,new,width,lookup)
    assert formed==winner_state(old+(new,),width)
    return dict(versions=1,events=len(old),literal_events=sum(d is None for e,d in decoded),
                bytes=sum(map(len,payload)),probes=len(cold.queries),
                misses=sum(not v for _,v in cold.queries),cold_links=sum(len(v) for _,v in cold.queries),
                locally_answered_links=local_returns)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts={}
    cases=load(HERE.parent/"append/cases.json.gz")
    for corpus,sub in (("Claude","claude"),("SWE","")):
        bank=load(HERE.parent/"event_retraction"/sub/"bank.json.gz")
        for i,window in enumerate(("fresh","retained")):
            key=corpus+"_"+window
            rows={(t,r[0]):r[5+i] for t,stream in bank.items() for r in stream}
            tallies={m:Counter() for m in ("plain","adaptive")}
            for record in cases[key]:
                if not record["version"]:
                    continue
                ev=tuple(Event.from_list(*e) for e in rows[record["trace"],record["step"]])
                for mode in tallies:
                    tallies[mode].update(experiment(ev[:-1],ev[-1],record["stats"]["width"],mode))
            facts[key]={m:dict(c) for m,c in tallies.items()}
            print(key,facts[key])
    rng=random.Random(680196)
    for i in range(1000):
        es=[]
        for j in range(rng.randint(2,3)):
            ps=rng.sample(range(1,8),rng.randrange(6))
            es.append(Event.from_list(j,rng.randint(max(1,len(ps)),20),ps))
        width=rng.randrange(3)
        for mode in ("plain","adaptive"):
            experiment(tuple(es[:-1]),es[-1],width,mode)
    write(HERE/"hybrid-results.json",dict(panels=facts,synthetic_cases=1000),args.verify)


if __name__=="__main__":
    main()
