"""CPU microbenchmark on frozen real windows and two specified mandatory-event densities."""
from functools import partial
import random
from statistics import median
import sys
from time import perf_counter_ns
from data import HERE,R69,read,save
from rank import canonical,enumeration,incremental,margins


def examples():
    bank=read(R69/"reachability/swe.json.gz")
    for sid,es in sorted(bank.items(),key=lambda entry:(-len(entry[1]),entry[0]))[:3]:
        yield "real-"+sid,tuple((d,tuple(ps)) for _,d,ps in es)
    rng=random.Random(70017)
    seq=[(12,tuple(rng.sample(range(50),12))) for _ in range(128)]
    for length in (16,32,64,128):
        yield "uniform-"+str(length),seq[:length]


def main(verify):
    raw=read(HERE/"times.json") if verify else {}
    summary={}
    for label,seq in examples():
        for period in (2,4):
            tag=label+"/"+str(period)
            mask=sum(1<<i for i in range(0,len(seq),period))
            plans={"canonical":canonical,"incremental":incremental,"margins":margins}
            if len(seq)-mask.bit_count()<=10:
                plans["enumerate"]=enumeration
            truth={tuple(sorted(f(seq,mask,3))) for f in plans.values()}
            assert len(truth)==1
            if not verify:
                raw[tag]={m:[] for m in plans}
                for cycle in range(6):
                    names=list(plans)
                    pos=cycle%len(names)
                    order=names[pos:]+names[:pos]
                    if cycle>=3:
                        order.reverse()
                    for method in order:
                        f=partial(plans[method],seq,mask,3)
                        a=perf_counter_ns()
                        for _ in range(5):
                            f()
                        raw[tag][method].append((perf_counter_ns()-a)/5)
            summary[tag]=dict(events=len(seq),mandatory=mask.bit_count(),files=len(truth.pop()),
                              median_us={m:round(median(t)/1000,3) for m,t in raw[tag].items()})
    save(HERE/"timing-summary.json",summary,verify)
    if not verify:
        save(HERE/"times.json",raw,False)
    print(summary)


if __name__=="__main__":
    main("--verify" in sys.argv)
