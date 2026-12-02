"""Independent exact oracle for arbitrary pinned masks and positive rational votes."""
from collections import Counter
from fractions import Fraction
from itertools import product
import random
import sys
from data import HERE,read,save
from rank import canonical,incremental,margins


def exact(events,flags,depth):
    scores=Counter()
    recent={}
    for i,((den,ps),yes) in enumerate(zip(events,flags,strict=True)):
        if yes:
            for j,p in enumerate(ps):
                scores[p]+=Fraction(1,den)
                recent[p]=(i,-j)
    return sorted(scores,key=lambda p:(scores[p],recent[p]),reverse=True)[:depth]


def check(events,mandatory,k,counts):
    pool=set()
    samples=[]
    for flags in product(*( (True,) if fixed else (False,True) for fixed in mandatory)):
        result=exact(events,flags,k)
        pool.update(result)
        samples.append((flags,result))
    m=sum(1<<j for j,y in enumerate(mandatory) if y)
    assert pool==canonical(events,m,k)==incremental(events,m,k)==margins(events,m,k),(events,mandatory,k)
    projected=tuple((d,[p for p in paths if p in pool]) for d,paths in events)
    for flags,out in samples:
        assert exact(projected,flags,k)==out
    counts.update(windows=1,masks=len(samples),projected_orders=len(samples),union_files=len(pool))


def audit():
    groups={}
    rng=random.Random(70013)
    for tag in ("ties","varying_weights"):
        counts=Counter()
        for i in range(310):
            n=rng.randrange(9)
            events=[(1 if tag=="ties" else rng.randrange(1,26),rng.sample(range(8),rng.randrange(8))) for _ in range(n)]
            opts=([False]*n,[True]*n,[bool(rng.getrandbits(1)) for _ in range(n)])
            for locks in opts:
                check(events,locks,rng.choice((0,1,2,3,7)),counts)
        groups[tag]=dict(counts)
    # Verify the causal cutoff and read-grounded pin policy from the archived projections.
    verified=0
    data=read(HERE/"episodes.json.gz")
    for row in read(HERE/"reads.json.gz"):
        ep=data[row["session"]]
        cutoff=row["cutoff"]
        events=[e for e in ep["search"] if e[0]<cutoff][-16:]
        locked=0
        for slot,(after,_,ps) in enumerate(events):
            for start,end,p in ep["reads"]:
                if end<cutoff and start>after and p in ps:
                    locked|=1<<slot
                    break
        assert locked==row["methods"]["read"]["mask"]
        assert row["source_steps"]==[x[0] for x in events]
        active=[(d,ps) for _,d,ps in events]
        gold=set()
        for flags in product(*( (True,) if locked>>j&1 else (False,True) for j in range(len(active)))):
            gold.update(exact(active,flags,3))
        assert gold==set(row["methods"]["read"]["files"])
        verified+=1
    groups["causal_queries"]=verified
    return groups


if __name__=="__main__":
    result=audit()
    save(HERE/"audit.json",result,"--verify" in sys.argv)
    print(result)
