"""Audit scalar runner-up maps and compare cost per requested batch of targets."""
from collections import Counter
import argparse
import gc
import gzip
from itertools import permutations
import json
from pathlib import Path
import platform
from random import Random
from statistics import median, mean
import sys
import time
import tracemalloc

import psutil
from comparisons import PLANS, Relative

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import study
from operators import sort_or_cohort

SEED=790514
SCENARIOS=("single","changed","all")


def inputs(jobs,selection):
    audit={}
    requests={}
    for uid in selection:
        case,fam,task,_,_,_,_=jobs[uid]
        events,fixed,groups,target=case
        names=sorted({p for _,row in events for p in row})
        scalar=sort_or_cohort(events,fixed,groups,False)
        worlds=1<<len(groups)
        current=1<<(worlds-1)
        changing=[p for p in names if scalar[p] and not scalar[p]&current]
        assert target in changing
        batches={"single":[target],"changed":changing,"all":names}
        stats={}
        for scenario,paths in batches.items():
            ref={p:scalar[p] for p in paths}
            for method,implementation in PLANS.items():
                answer=implementation(case,paths)
                assert answer==ref,(uid,method,scenario)
            work=Counter()
            assert Relative(case,work).maps(paths)==ref
            stats[scenario]=dict(files=len(paths),worlds=worlds,**work)
            requests[uid,scenario]=(case,paths,ref)
        audit[uid]=dict(family=fam,task=task,scenarios=stats,
                        sha256=study.digest([[p,format(scalar[p],"x")] for p in names]))
    return audit,requests


def collect(requests):
    rng=Random(SEED)
    keys=list(requests)
    orders={k:list(permutations(PLANS)) for k in keys}
    for seq in orders.values():
        rng.shuffle(seq)
    raw={}
    proc=psutil.Process()
    allowed=proc.cpu_affinity()
    enabled=gc.isenabled()
    try:
        proc.cpu_affinity([allowed[0]])
        gc.disable()
        for case,paths,ref in requests.values():
            for method in PLANS.values():
                assert method(case,paths)==ref
        for rep in range(6):
            rng.shuffle(keys)
            for k in keys:
                uid,scenario=k
                case,paths,ref=requests[k]
                row=raw.setdefault(uid,{}).setdefault(scenario,{})
                for method in orders[k][rep]:
                    start=time.perf_counter_ns()
                    val=PLANS[method](case,paths)
                    elapsed=time.perf_counter_ns()-start
                    assert val==ref and elapsed>0
                    row.setdefault(method,{"ns":[]})["ns"].append(elapsed)
        # One independent Python allocation profile per registered task/method/batch.
        for k in keys:
            uid,scenario=k
            case,paths,ref=requests[k]
            for method in orders[k][0]:
                tracemalloc.start()
                try:
                    val=PLANS[method](case,paths)
                    _,peak=tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                assert val==ref and peak>0
                raw[uid][scenario][method]["bytes"]=peak
    finally:
        if enabled:
            gc.enable()
        proc.cpu_affinity(allowed)
    return dict(raw=raw,cpu=allowed[0],seed=SEED,python=platform.python_version(),platform=platform.platform())


def aggregate(audit,timing):
    out={}
    assert set(audit)==set(timing["raw"])
    for family in sorted({v["family"] for v in audit.values()}):
        keys=[k for k in sorted(audit) if audit[k]["family"]==family]
        summary={}
        for sc in SCENARIOS:
            samples={}
            mem={}
            for m in PLANS:
                vals=[timing["raw"][k][sc][m] for k in keys]
                assert all(len(v["ns"])==6 and min(v["ns"])>0 and v["bytes"]>0 for v in vals)
                samples[m]=[median(v["ns"])/1000 for v in vals]
                mem[m]=[v["bytes"] for v in vals]
            deltas={}
            for lhs,rhs in (("Relative","One"),("Relative","All"),("One","All")):
                diffs=[a-b for a,b in zip(samples[lhs],samples[rhs],strict=True)]
                rng=Random(SEED)
                boot=[mean(rng.choices(diffs,k=len(keys))) for _ in range(2000)]
                deltas[lhs+"-"+rhs]=dict(mean=mean(diffs),ci=[study.quantile(boot,.025),study.quantile(boot,.975)],
                                          wins=sum(x<0 for x in diffs),ties=diffs.count(0))
            metrics=lambda cols:{m:dict(p50=median(v),p95=study.quantile(v,.95)) for m,v in cols.items()}
            work=sum((Counter(audit[k]["scenarios"][sc]) for k in keys),Counter())
            summary[sc]=dict(tasks=len(keys),work=work,timing_us=metrics(samples),peak_bytes=metrics(mem),paired_us=deltas)
        out[family]=summary
    return out


def store(out,name,value,verify):
    path=out/name
    if verify:
        assert study.read(path)==value,path
        return
    raw=(json.dumps(value,ensure_ascii=True,sort_keys=True,indent=None if name.endswith(".gz") else 2)+"\n").encode()
    with path.open("xb") as f:
        f.write(gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--out",type=Path,default=HERE)
    args=cli.parse_args()
    args.out.mkdir(exist_ok=True,parents=True)
    jobs,selection=study.load()
    audit,requests=inputs(jobs,selection)
    store(args.out,"audit.json.gz",audit,args.verify)
    timing=study.read(args.out/"times.json.gz") if args.verify else collect(requests)
    if not args.verify:store(args.out,"times.json.gz",timing,False)
    summary=aggregate(audit,timing)
    store(args.out,"summary.json",summary,args.verify)
    print("Validated",len(selection),"task blocks and scalar maps. Primary single-file p95 (us):",
          {m:v["p95"] for m,v in summary["claude"]["single"]["timing_us"].items()})
