"""Exhaustive independent reference using Fraction votes and stream-based filling of visible files."""
import argparse
from fractions import Fraction
from itertools import chain, combinations, islice
from pathlib import Path
import random

from run import HERE, load, minimize, total_edges, write


def literal(events, masks, pool, h, imports):
    result=[]
    for active in masks:
        votes={}
        for i in reversed(active):
            d,paths=events[i]
            for p in paths:
                votes[p]=votes.get(p,0)+Fraction(1,d)
        ordered=sorted(votes,key=votes.__getitem__,reverse=True)
        for supplement in ((),imports):
            moves=list(dict.fromkeys([*ordered[:2],*supplement]))[:2]
            stream=chain(range(1,h+1),moves,(p for p in range(h+1,pool+1) if p not in moves))
            result.append(tuple(islice(stream,min(pool,3))))
    return result


def inspect(events,cold,pool,h,imports,expected_min,unrestricted):
    indices=list(range(cold,len(events)))
    masks=set()
    for k in range(len(indices)+1):
        for hot in combinations(indices,k):
            masks.add(hot)
            masks.add(tuple((list(range(cold))+list(hot))[-3:]))
    masks=sorted(masks)
    targets=literal(events,masks,pool,h,imports)
    reachable={p for trio in targets for p in trio}
    pairs=[(i,p) for i,(_,group) in enumerate(events) for p in group if unrestricted or p in reachable]
    for k in range(expected_min):
        for trial in combinations(pairs,k):
            g=[(d,tuple(p for p in group if (i,p) in trial)) for i,(d,group) in enumerate(events)]
            assert literal(g,masks,pool,h,imports)!=targets, (g, k, expected_min)
    return masks,targets


def original():
    res={}
    for name,panel in load(HERE/"projection.json.gz").items():
        seen=set()
        for pool,h,im,cold,ballots,output,lo,hi in panel.values():
            events=tuple((d, tuple(ps)) for _,d,ps in ballots)
            key=events,pool,h,tuple(im),cold
            if key in seen:
                continue
            seen.add(key)
            assert lo==hi==sum(len(ps) for _,ps in output)
            masks,target=inspect(events,cold,pool,h,im,hi,sum(len(ps) for _,ps in events)<=10)
            assert literal(output,masks,pool,h,im)==target
        res[name]=len(seen)
    return res


def synthetic():
    rng=random.Random(680723)
    results={"trials":0,"greedy_suboptimal":0,"strict_excess":0}
    examples={}
    for _ in range(500):
        hot=rng.randrange(1,4)
        cold=rng.randrange(3) if hot==3 else 0
        pool=7
        h=rng.randrange(1,4)
        ids=list(range(h+1,pool+1))
        im=tuple(rng.sample(ids,rng.randrange(3)))
        events=tuple((rng.randint(max(len(ps),1),5),ps) for ps in
                     [tuple(rng.sample(ids,rng.randrange(3))) for __ in range(hot+cold)])
        banks,greedy,best,lo,hi,_,exact=minimize(events,cold,pool,h,im)
        assert exact and lo==hi
        masks,gold=inspect(events,cold,pool,h,im,hi,True)
        assert literal(best,masks,pool,h,im)==gold
        for label,test in (("greedy_suboptimal",greedy),("strict_excess",banks["joint"])):
            if total_edges(test)>hi:
                results[label]+=1
                examples.setdefault(label, dict(events=events,cold=cold,pool=pool,h=h,imports=im,
                                                optimal=hi,control_edges=total_edges(test)))
        results["trials"]+=1
    return {"counts":results,"examples":examples}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts=dict(independent_minima=original(),synthetic=synthetic())
    write(HERE/"audit.json",facts,args.verify)
    print(facts)
