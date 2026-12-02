"""Balanced fixed-window construction microbenchmark. Validate sets, checksum workloads and replay timings."""
import argparse
from hashlib import sha256
import json
from platform import python_version
import random
from statistics import median
from time import perf_counter_ns

from bank import HERE,read,save
from reach import canonical,closure,enumeration,postings,project,rank


def inputs():
    rng=random.Random(69013)
    bank=[(12,tuple(rng.sample(range(50),12))) for _ in range(128)]
    cases={"uniform-"+str(n):bank[:n] for n in (4,8,12,16,32,64,128)}
    real=read(HERE/"swe.json.gz")
    for rows in real.values():
        for end in range(1,len(rows)+1):
            cases.setdefault("real-"+str(end),[(d,tuple(ps)) for _,d,ps in rows[:end]])
    return cases


def run_trial(events,loops,fn):
    start=perf_counter_ns()
    for _ in range(loops):
        answer=fn(events,3)
    return answer,(perf_counter_ns()-start)/loops


def run(verify):
    raw=read(HERE/"times.json") if verify else {}
    summary={}
    for name,events in inputs().items():
        algos={"canonical":canonical,"intersection":closure,"postings":postings}
        if len(events)<=10:
            algos["exhaustive"]=enumeration
        expected=closure(events,3)
        uid=sha256(json.dumps(events,separators=(",",":")).encode()).hexdigest()
        if verify:
            timings=raw[name]
            assert timings["sha256"]==uid and set(timings["samples_ns"])==set(algos)|{"full_read","projected_read"}
            assert all(f(events,3)==expected for f in algos.values())
        else:
            samples={k:[] for k in algos}
            samples.update(full_read=[],projected_read=[])
            filtered=project(events,expected)
            # All-active query is measured separately; it is not a mask-distribution estimate.
            mask=(1<<len(events))-1
            qans=rank(events,mask,3)
            assert rank(filtered,mask,3)==qans
            funcs=dict(algos)
            funcs["full_read"]=lambda es,k:rank(es,mask,k)
            funcs["projected_read"]=lambda es,k:rank(filtered,mask,k)
            methods=list(funcs)
            for i in range(7):
                rotated=methods[i%len(methods):]+methods[:i%len(methods)]
                for m in rotated:
                    loops=1 if m=="exhaustive" else 4
                    target,meter=run_trial(events,loops,funcs[m])
                    assert target==(qans if m in ("full_read","projected_read") else expected)
                    samples[m].append(meter)
            timings=dict(sha256=uid,samples_ns=samples,python=python_version())
            raw[name]=timings
        summary[name]=dict(events=len(events),unique=len({p for _,ps in events for p in ps}),winners=len(expected),
                           median_us={m:round(median(v)/1000,3) for m,v in timings["samples_ns"].items()})
    save(HERE/"timing-summary.json",summary,verify)
    if not verify:
        save(HERE/"times.json",raw,False)
    print({k:v for k,v in summary.items() if k in ("uniform-8","uniform-128","real-9")})


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    run(cli.parse_args().verify)
