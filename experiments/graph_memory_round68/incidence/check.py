"""Independent brute-force minimum from full ballots and literal Fraction-based rescoring."""
import argparse
from fractions import Fraction
from itertools import combinations, permutations, product
from pathlib import Path
import random

from measure import load, write
from solve import solve

HERE=Path(__file__).resolve().parent


def read_all(events,r):
    out=[]
    for mask in range(1<<len(events)):
        first=[]
        votes={}
        for i in range(len(events)-1,-1,-1):
            if mask & (1<<i):
                den,items=events[i]
                for item in items:
                    if item not in votes:
                        first.append(item)
                        votes[item]=Fraction()
                    votes[item]+=Fraction(1,den)
        out.append(tuple(sorted(first,key=votes.__getitem__,reverse=True)[:r]))
    return tuple(out)


def brute(events,r,filter_losers):
    targets=read_all(events,r)
    winners={item for ids in targets for item in ids}
    pairs=[(i,item) for i,(_,group) in enumerate(events) for item in group
           if item in winners or not filter_losers]
    for k in range(len(winners),len(pairs)+1):
        for chosen in combinations(pairs,k):
            if {p for _,p in chosen}!=winners:
                # k may exceed the number of winners: allowing extra never-winning nodes
                # cannot produce a smaller witness. When unrestricted, nonetheless test such candidates.
                if filter_losers or not winners.issubset({p for _,p in chosen}):
                    continue
            by=[[] for _ in events]
            for i,p in chosen:
                by[i].append(p)
            compact=tuple((d,tuple(ps)) for (d,_),ps in zip(events,by,strict=True))
            if read_all(compact,r)==targets:
                return k
    raise AssertionError("Full graph must preserve itself")


def source_checks(folder):
    archive=load(folder/"records.json.gz")
    report={}
    for name,panel in archive.items():
        seen=set()
        known={}
        repeated=0
        for row in panel.values():
            r,whole,short,lb,ub,exact=row
            events=tuple((d,tuple(ps)) for _,d,ps in whole)
            reduced=tuple((d,tuple(ps)) for d,ps in short)
            assert all(i<=j for i,j in [(len(x),len(y)) for (_,x),(_,y) in zip(reduced,events,strict=True)])
            for (_,x),(d,y) in zip(reduced,events,strict=True):
                it=iter(y)
                assert all(any(e==v for e in it) for v in x)
            assert read_all(reduced,r)==read_all(events,r)
            assert ub==sum(len(ps) for _,ps in reduced) and lb<=ub
            key=(events,r)
            if key not in seen:
                seen.add(key)
                atoms=sum(len(ps) for _,ps in events)
                wins={p for rank in read_all(events,r) for p in rank}
                live=sum(len(set(ps)&wins) for _,ps in events)
                if atoms<=10 or live<=12:
                    known[key]=brute(events,r,filter_losers=(atoms>10))
                    assert ub==known[key] if exact else lb<=known[key]<=ub
            repeated+=key in known
        report[name]=dict(versions=len(panel),unique=len(seen),brute_unique=len(known),
                          versions_with_independent_minimum=repeated)
    return report


def simulations():
    groups=[(),(1,),(2,)]+list(permutations((1,2),2))
    examined=shortcut_fails=redundant_links=0
    def check(events,r):
        nonlocal examined,shortcut_fails,redundant_links
        expected=read_all(events,r)
        obs=solve(events,r)
        assert obs.exact and obs.upper==brute(events,r,False) and read_all(obs.events,r)==expected
        union={p for rank in expected for p in rank}
        redundant_links+=sum(len(set(ps)&union) for _,ps in events)>obs.upper
        shortcut=tuple((d,ps[:r]) for d,ps in events)
        shortcut_fails+=read_all(shortcut,r)!=expected
        examined+=1
    for m in range(4):
        for slots in product(groups,repeat=m):
            for r in range(3):
                check(tuple((max(1,len(ps)),ps) for ps in slots),r)
    rng=random.Random(680196)
    for _ in range(600):
        r=rng.choice((1,2))
        events=tuple((rng.randint(max(len(ps),1),20),ps) for ps in
                     [tuple(rng.sample((1,2,3,4),rng.randint(0,3))) for __ in range(3)])
        check(events,r)
    witness=((2,(1,3)),(2,(2,3)))
    assert read_all(witness,1)[-1]==(3,)
    assert read_all(tuple((n,ps[:1]) for n,ps in witness),1)[-1]==(2,)
    return dict(small_banks=examined,head_only_fails=shortcut_fails,
                union_edge_reduction=redundant_links,cross_event_example=witness)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--folder",type=Path,default=HERE)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts=dict(real=source_checks(args.folder),synthetic=simulations())
    write(args.folder/"independent.json",facts,args.verify)
    print(facts)
