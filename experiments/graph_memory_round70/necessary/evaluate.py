"""Intersect all admitted top-k lists, verify both rank witnesses, and inspect held reads."""
from collections import Counter
from itertools import product
import random
from fractions import Fraction
from pathlib import Path
import sys
from ranges import bounds
from data import HERE as PIN,R69,read,save
from rank import ranking

HERE=Path(__file__).resolve().parent


def rank_oracle(es,mask):
    total=Counter()
    pos={}
    for i,(den,paths) in enumerate(es):
        if mask & (1<<i):
            for j,p in enumerate(paths):
                total[p]+=Fraction(1,den)
                pos[p]=(-i,j)
    return sorted(total,key=lambda p:(-total[p],pos[p]))


def verify(es,m,k):
    ranges=bounds(es,m)
    observed={p:set() for p in ranges}
    intersect=set(ranges)
    union=set()
    worlds={}
    for bits in product(*[(True,) if m>>j&1 else (False,True) for j in range(len(es))]):
        mask=sum(1<<j for j,y in enumerate(bits) if y)
        order=rank_oracle(es,mask)
        worlds[mask]=order
        intersect.intersection_update(order[:k])
        union.update(order[:k])
        for p in ranges:
            observed[p].add(order.index(p)+1 if p in order else None)
    for p,r in ranges.items():
        available=observed[p]-{None}
        assert (r["low"],r["high"],r["can_be_absent"])==(min(available),max(available),None in observed[p])
        assert worlds[r["best_mask"]].index(p)+1==r["low"]
        assert worlds[r["worst_mask"]].index(p)+1==r["high"]
    assert intersect=={p for p,r in ranges.items() if not r["can_be_absent"] and r["high"]<=k}
    assert union=={p for p,r in ranges.items() if r["low"]<=k}
    return ranges,intersect,union,len(worlds)


def panel(es,m,k=3):
    ranges,sure,possible,masks=verify(es,m,k)
    full=set(ranking(es,(1<<len(es))-1,k))
    fixed=set(ranking(es,m,k))
    simple={p for p,r in ranges.items() if not r["can_be_absent"] and r["single_adverse_rank"]<=k}
    assert sure<=simple and sure<=fixed and sure<=full and full<=possible
    counts=Counter(windows=1,addresses=len(ranges),masks=masks,guaranteed=len(sure),possible=len(possible),
                   nonempty_guarantee=bool(sure),conditional_full=len(full-sure),conditional_fixed=len(fixed-sure),
                   false_guarantee_simple=len(simple-sure),windows_simple_wrong=(simple!=sure),
                   endpoints_disagree=sum(r["single_adverse_rank"] is not None and r["high"]!=r["single_adverse_rank"] for r in ranges.values()))
    return counts,sure,possible,ranges


def measure():
    summary={}
    counterexample=None
    for name,file in (("swe",R69/"reachability/swe.json.gz"),("swe-agent",R69/"transfer/swe-agent.json.gz")):
        total=Counter()
        for sid,seq in read(file).items():
            es=[]
            for tag,d,ps in seq:
                es=(es+[(d,ps)])[-16:]
                m=1<<(len(es)-1)
                c,sure,possible,r=panel(es,m)
                total.update(c)
        summary[name]=dict(total)
    data=read(PIN/"episodes.json.gz")
    groups={}
    for item in read(PIN/"reads.json.gz"):
        cutoff=item["cutoff"]
        ep=data[item["session"]]
        es=[(d,ps) for t,d,ps in ep["search"] if t<cutoff][-16:]
        mask=item["methods"]["read"]["mask"]
        c,sure,possible,ranges=panel(es,mask)
        assert sorted(possible)==item["methods"]["read"]["files"]
        target=item["target"]
        c.update(sure_hit=target in sure,conditional_hit=target in possible-sure,impossible_or_unseen_hit=target not in possible)
        for tag in item["strata"]:
            groups.setdefault(tag,Counter()).update(c)
        if c["windows_simple_wrong"] and counterexample is None:
            p=next(p for p,r in ranges.items() if not r["can_be_absent"] and r["single_adverse_rank"]<=3<r["high"])
            counterexample=dict(session=item["session"],cutoff=cutoff,mandatory=mask,events=es,file=p,**ranges[p])
    rng=random.Random(70091)
    totals=Counter()
    for _ in range(420):
        n=rng.randrange(9)
        es=[(rng.choice((1,1,2,7,9)),rng.sample(range(8),rng.randrange(8))) for _ in range(n)]
        m=rng.randrange(1<<n)
        c,*_=panel(es,m,rng.choice((0,1,2,3,7)))
        totals.update(c)
    crafted=((1,(3,4,0,1)),(2,(3,4,1,0)))
    c,sure,_,r=panel(crafted,1)
    assert r[0]["single_adverse_rank"]==3 and r[0]["high"]==4 and 0 not in sure
    return dict(search=summary,reads={k:dict(v) for k,v in groups.items()},random=dict(totals),
                observed_simple_failure=counterexample,constructed=dict(events=crafted,mandatory=1,file=0,result=r[0]))


if __name__=="__main__":
    facts=measure()
    save(HERE/"results.json",facts,"--verify" in sys.argv)
    print(facts["search"],facts["reads"]["mixed"],facts["random"])
