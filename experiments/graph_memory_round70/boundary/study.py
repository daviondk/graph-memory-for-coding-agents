"""Classify every observed window, check against independent worlds, time exact full-answer plans."""
from collections import Counter
import importlib.util
from pathlib import Path
import random
from statistics import median
import sys
from time import perf_counter_ns
from certificate import classify
from data import HERE as PIN,R69,read,save
from rank import canonical,incremental,margins
from audit import exact
from itertools import product

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("pinned_bench",PIN/"bench.py")
bench=importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def panels():
    rows={}
    for source,file in (("swe",R69/"reachability/swe.json.gz"),("swe-agent",R69/"transfer/swe-agent.json.gz"),
                        ("mimo",R69/"reachability/mimo.json.gz"),("new-mimo",R69/"reachability/new-mimo.json.gz")):
        result={}
        for seq in read(file).values():
            window=[]
            for _,den,ps in seq:
                window=(window+[(den,tuple(ps))])[-16:]
                n=len(window)
                for tag,mask in (("last",1<<(n-1)),("free",0),
                                 ("half",sum(1<<j for j in range(0,n,2))),("quarter",sum(1<<j for j in range(0,n,4)))):
                    counts=result.setdefault(tag,Counter())
                    seen,c=classify(window,mask,3,True)
                    assert seen==incremental(window,mask,3)
                    counts.update(c)
                    counts.update(windows=1,addresses=len({p for _,ps in window for p in ps}),reached=len(seen))
        rows[source]={k:dict(v) for k,v in result.items()}
    return rows


def independent():
    rng=random.Random(70045)
    counts=Counter()
    for _ in range(450):
        n=rng.randrange(9)
        events=[(rng.choice((1,1,2,3,7,9)),rng.sample(range(8),rng.randrange(8))) for _ in range(n)]
        fixed=rng.randrange(1<<n)
        k=rng.choice((0,1,2,3,5))
        gold=set()
        for flags in product(*[(True,) if fixed>>j&1 else (False,True) for j in range(n)]):
            gold.update(exact(events,flags,k))
            counts["masks"]+=1
        found,c=classify(events,fixed,k,True)
        assert found==gold
        counts.update(windows=1)
        counts.update(c)
    return dict(counts)


def speed(verify):
    raw=read(HERE/"times.json") if verify else {}
    output={}
    for name,events in bench.examples():
        for period in (2,4):
            tag=name+"/"+str(period)
            mask=sum(1<<i for i in range(0,len(events),period))
            plans=dict(latest_bound=classify,full_incremental=incremental,canonical=canonical,margins=margins)
            assert len({tuple(sorted(f(events,mask,3))) for f in plans.values()})==1
            if not verify:
                raw[tag]={m:[] for m in plans}
                for cycle in range(8):
                    names=list(plans)
                    pos=cycle%len(names)
                    order=names[pos:]+names[:pos]
                    if cycle>=4:
                        order.reverse()
                    for method in order:
                        f=plans[method]
                        start=perf_counter_ns()
                        for _ in range(4):
                            f(events,mask,3)
                        raw[tag][method].append((perf_counter_ns()-start)/4)
            _,counts=classify(events,mask,3,True)
            output[tag]=dict(events=len(events),classifications=dict(counts),
                             median_us={m:round(median(v)/1000,3) for m,v in raw[tag].items()})
    if not verify:
        save(HERE/"times.json",raw)
    return output


if __name__=="__main__":
    verify="--verify" in sys.argv
    stats=dict(real=panels(),audit=independent(),bench=speed(verify))
    save(HERE/"results.json",stats,verify)
    print(stats["real"]["swe"],stats["audit"])
    for k in ("uniform-32/4","uniform-128/2","uniform-128/4"):
        print(k,stats["bench"][k])
