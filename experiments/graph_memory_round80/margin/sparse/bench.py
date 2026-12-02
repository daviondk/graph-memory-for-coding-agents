"""Paired cold timings and traced memory for symbolic and integer recency keys."""
import argparse
from collections import Counter,defaultdict
import gc
import gzip
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import platform
from random import Random
from statistics import median,mean
import time
import tracemalloc
import psutil

from linear import PLANS,sparse
import study as base
from operators import conditional,distances,worlds

HERE=Path(__file__).resolve().parent
SEED=803617


def save(name,obj,verify):
    raw=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    file=HERE/name
    if verify:
        old=file.read_bytes()
        assert (gzip.decompress(old) if name.endswith(".gz") else old)==raw,name
    else:
        with file.open("xb") as f:
            f.write(gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw)


def prepare():
    cases,meta=base.panels()
    for n in (256,512,1024,2048):
        for run in range(8):
            rng=Random(base.SEED+n*100+run)
            events=[]
            for _ in range(n+1):
                width=rng.randint(1,8)
                events.append((width,rng.sample(range(32),width)))
            k=f"synthetic-{n}-{run}"
            cases[k]=base.single_groups(events)
            meta[k]=dict(panel="synthetic",family=str(n),task=run)
    return cases,meta


def audit(cases,meta):
    data={}
    for k,case in cases.items():
        events,anchor,groups=case
        answers={m:f(case) for m,f in PLANS.items()}
        ref=answers["Packed"]
        target=distances(ref)
        # Repeated methods often return the same witness. Validate each distinct one once.
        owners=defaultdict(set)
        for out in answers.values():
            assert out[0]==ref[0] and distances(out)==target
            for p,mask in out[1].items():
                if mask is not None:
                    owners[mask].add(p)
        for mask,paths in owners.items():
            kept=base.independent(case,mask)
            assert all(p in kept and (ref[0] not in kept or kept[p]>kept[ref[0]]) for p in paths)
        if len(groups)<=8:
            assert distances(worlds(case))==target
        if len(groups)>128 and meta[k]["task"]==0:
            sub=events,anchor|sum(groups[16:]),groups[:16]
            assert distances(conditional(sub))==distances(sparse(sub))
            small=events,anchor|sum(groups[8:]),groups[:8]
            assert distances(worlds(small))==distances(sparse(small))
        counts=Counter()
        assert sparse(case,counts)==answers["Sparse"]
        sig=sha256(json.dumps(sorted(target.items())).encode()).hexdigest()
        data[k]=dict(**meta[k],groups=len(groups),mentions=sum(len(ps) for d,ps in events),
                     answer_sha256=sig,retained_tag_comparisons=counts["retained_tag_comparisons"])
    return data


def collect(cases):
    proc=psutil.Process()
    allowed=proc.cpu_affinity()
    enabled=gc.isenabled()
    rng=Random(SEED)
    orders={}
    raw=defaultdict(lambda:defaultdict(dict))
    for k in sorted(cases):
        orders[k]=list(permutations(PLANS))
        rng.shuffle(orders[k])
    try:
        proc.cpu_affinity([allowed[-1]])
        gc.disable()
        for case in cases.values():
            for f in PLANS.values():
                f(case)
        for rep in range(6):
            keys=list(cases)
            rng.shuffle(keys)
            for k in keys:
                for m in orders[k][rep]:
                    f=PLANS[m]
                    start=time.perf_counter_ns()
                    val=f(cases[k])
                    end=time.perf_counter_ns()
                    raw[k][m].setdefault("ns",[]).append(end-start)
                    assert val[0] is not None
        for k in sorted(cases):
            for m in orders[k][0]:
                tracemalloc.start()
                try:
                    val=PLANS[m](cases[k])
                    _,peak=tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                raw[k][m]["bytes"]=peak
    finally:
        if enabled:
            gc.enable()
        proc.cpu_affinity(allowed)
    return dict(cpu=allowed[-1],os=platform.platform(),seed=SEED,raw=raw)


def summarize(meta,timing):
    panels=defaultdict(list)
    for k,item in sorted(meta.items()):
        panels[item["panel"]+"/"+item["family"]].append(k)
    output={}
    for label,keys in panels.items():
        by={}
        for m in PLANS:
            t=[median(timing["raw"][k][m]["ns"])/1000 for k in keys]
            mem=[timing["raw"][k][m]["bytes"] for k in keys]
            by[m]=dict(mean=mean(t),p50=median(t),p95=base.pct(t,.95),peak_p95_bytes=base.pct(mem,.95))
        d=[(median(timing["raw"][k]["Sparse"]["ns"])-median(timing["raw"][k]["Packed"]["ns"]))/1000 for k in keys]
        rng=Random(SEED)
        bs=[sum(rng.choices(d,k=len(d)))/len(d) for _ in range(5000)]
        output[label]=dict(n=len(keys),methods=by,sparse_minus_packed=dict(mean=mean(d),
                           ci=[base.pct(bs,.025),base.pct(bs,.975)],wins=sum(x<0 for x in d)),
                           tie_checks=sum(meta[k]["retained_tag_comparisons"] for k in keys))
    return output


def main(verify):
    cases,meta=prepare()
    data=audit(cases,meta)
    save("audit.json.gz",data,verify)
    if verify:
        timing=base.read(HERE/"times.json.gz")
    else:
        timing=collect(cases)
        save("times.json.gz",timing,False)
    assert set(timing["raw"])==set(cases)
    assert all(len(val["ns"])==6 and min(val["ns"])>0 and val["bytes"]>0 for row in timing["raw"].values() for val in row.values())
    result=summarize(data,timing)
    save("results.json",result,verify)
    for n in ("short/moatless","synthetic/128","synthetic/2048"):
        print(n,result[n])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
