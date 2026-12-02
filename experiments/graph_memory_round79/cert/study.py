"""Audit all targets; time cold boundaries and two individually requested diagnoses by task."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import permutations
import gc
import gzip
import json
from math import ceil
from pathlib import Path
import platform
from random import Random
from statistics import median, mean
import sys
import time

import psutil
from certificates import HERE, EXP, Materialized, Conditional, bits, order

sys.path.insert(0,str(EXP/"graph_memory_round77/pins"))
from importlib.util import module_from_spec,spec_from_file_location
spec=spec_from_file_location("r77_pins",EXP/"graph_memory_round77/pins/study.py")
pins=module_from_spec(spec)
spec.loader.exec_module(pins)

PINS=EXP/"graph_memory_round77/pins/answers.json.gz"
CORES=EXP/"graph_memory_round78/conflicts/diagnoses.json.gz"
DEMO=EXP/"graph_memory_round78/conflicts/example.json"
METHODS=("All","One","Oracle")
SCENARIOS=("boundary","first","next")
CAPS=("unlimited","minimum")
SEED=790513


def digest(obj):
    return sha256(json.dumps(obj,ensure_ascii=True,separators=(",",":")).encode()).hexdigest()


def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def store(name,obj,verify):
    file=HERE/name
    raw=(json.dumps(obj,sort_keys=True,ensure_ascii=False,indent=None if name.endswith(".gz") else 2)+"\n").encode()
    if verify:
        assert read(file)==json.loads(raw),file
    else:
        with file.open("xb") as f:
            f.write(gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw)


def submasks(mask):
    sub=mask
    while sub:
        yield sub
        sub=(sub-1)&mask
    yield 0


def load():
    ref={(r["family"],tuple(r["window"]),r["file"]):r["budgets"] for r in read(CORES)}
    stored={(r["family"],tuple(r["window"])):r["rows"] for r in read(PINS)}
    demo=read(DEMO)
    all_jobs={}
    chosen={}
    for fam,window,task,_,events,fixed,groups,_ in pins.census():
        wk=fam,tuple(window)
        if wk not in stored:
            continue
        _,costs=pins.encode_weights(events,groups)
        for target,base,answers in stored[wk]:
            uid=digest([fam,window,target])
            axes=pins.subset_table(bits(base))
            visits=sorted(axes[1:],key=lambda p:digest([uid,p]))[:2]
            if len(visits)==1:
                visits*=2
            assert len(visits)==2
            expected={}
            for cap in CAPS:
                table={p:m for p,m in zip(axes,answers,strict=True) if m is not None and
                       (cap=="unlimited" or costs[m]==costs[base])}
                b=ref[fam,tuple(window),target][cap]
                expected[cap]=(b["traces"],b["cores"],table)
            is_demo=(fam==demo["family"] and window==demo["window"] and target==demo["target"])
            all_jobs[uid]=((events,fixed,groups,target),fam,task,base,visits,expected,is_demo)
            k=fam,task
            chosen[k]=min(uid,chosen.get(k,uid))
    assert len(all_jobs)==len(ref)==3440
    return all_jobs,sorted(chosen.values())


def truth(p,cores,table):
    release=min((p^s for s in submasks(p) if s in table),key=order)
    return min((c for c in cores if not c&~p),default=None),release,table[p^release]


def prepare(method,case,cap,instrument=False):
    if method=="Oracle":
        return Conditional(case,cap,instrument)
    return Materialized(case,cap,method)


def audit(all_jobs,selection):
    selected=set(selection)
    totals=defaultdict(Counter)
    certificates=[]
    for uid,(case,fam,task,base,visits,expected,is_demo) in sorted(all_jobs.items()):
        for cap in CAPS:
            traces,cores,table=expected[cap]
            quota=totals[fam,cap]
            quota["targets"]+=1
            query_masks=list(submasks(base)) if is_demo else visits
            for method in METHODS:
                plan=prepare(method,case,cap,True)
                assert base==plan.base
                assert (traces,cores)==plan.boundary(),(uid,cap,method)
                if method=="Oracle":
                    quota["boundary_oracle_calls"]+=len(plan.cache)
                    quota["boundary_oracle_assessed"]+=plan.internal["assessed"]
                    quota["all_bit_worlds"]+=(1<<len(case[2]))
                    n_boundary=len(plan.cache)
                # Independent inequalities for every protection subset, archived reference table.
                if method=="Oracle":
                    for p in submasks(base):
                        assert (p in table)==(not any(not c&~p for c in cores))==any(not p&t for t in traces)
                        quota["pin_selections"]+=1
                # A first visit may not reuse any earlier construction or conditional response.
                if method=="Oracle":
                    plan=prepare(method,case,cap,True)
                costs=[]
                for p in query_masks:
                    assert plan.visit(p)==truth(p,cores,table),(uid,cap,method,p)
                    if method=="Oracle":
                        costs.append(len(plan.cache))
                if method=="Oracle":
                    quota["point_visits_checked"]+=len(query_masks)
                    if uid in selected:
                        certificates.append([uid,fam,task,cap,len(case[2]),base,*visits,n_boundary,costs])
    return {"by_family":{fam:{cap:dict(totals[fam,cap]) for cap in CAPS} for fam,_ in sorted(totals)},
            "selected":certificates,"sources_sha256":{p.relative_to(EXP).as_posix():sha256(p.read_bytes()).hexdigest()
                                                    for p in (PINS,CORES,DEMO)}}


def workload(plan_name,case,cap,visit1,visit2,scenario):
    if scenario=="next":
        plan=prepare(plan_name,case,cap)
        plan.visit(visit1)
        start=time.perf_counter_ns()
        out=plan.visit(visit2)
        return out,time.perf_counter_ns()-start
    start=time.perf_counter_ns()
    plan=prepare(plan_name,case,cap)
    out=plan.boundary() if scenario=="boundary" else plan.visit(visit1)
    return out,time.perf_counter_ns()-start


def collect(jobs,selection):
    rng=Random(SEED)
    keys=[(uid,cap,scenario) for uid in selection for cap in CAPS for scenario in SCENARIOS]
    orders={k:list(permutations(METHODS)) for k in keys}
    for schedule in orders.values():
        rng.shuffle(schedule)
    raw={}
    proc=psutil.Process()
    old_cpu=proc.cpu_affinity()
    enabled=gc.isenabled()
    try:
        # Use the first allowed CPU; other independent benchmarks use the last logical CPU.
        proc.cpu_affinity([old_cpu[0]])
        gc.disable()
        for uid in selection:
            case,fam,task,base,visits,expected,_=jobs[uid]
            for m in METHODS:
                workload(m,case,CAPS[0],*visits,"first")
        for rep in range(6):
            rng.shuffle(keys)
            for uid,cap,sc in keys:
                case,fam,task,base,visits,expected,_=jobs[uid]
                traces,cores,table=expected[cap]
                want=(traces,cores) if sc=="boundary" else truth(visits[sc=="next"],cores,table)
                seq=orders[uid,cap,sc][rep]
                for m in seq:
                    value,ns=workload(m,case,cap,*visits,sc)
                    assert value==want and ns>0
                    raw.setdefault(uid,{}).setdefault(cap,{}).setdefault(sc,{}).setdefault(m,[]).append(ns)
        return dict(raw=raw,cpu=old_cpu[0],python=platform.python_version(),platform=platform.platform(),seed=SEED)
    finally:
        if enabled:
            gc.enable()
        proc.cpu_affinity(old_cpu)


def quantile(values,p):
    return sorted(values)[ceil(len(values)*p)-1]


def agg(jobs,selection,timing):
    stats={}
    for fam in sorted({jobs[k][1] for k in selection}):
        fkeys=[k for k in selection if jobs[k][1]==fam]
        assert len({jobs[k][2] for k in fkeys})==len(fkeys)
        panels={"all":fkeys}
        if fam=="claude":
            varied=[k for k in fkeys if jobs[k][4][0]!=jobs[k][4][1]]
            if varied:
                panels["distinct_visits"]=varied
        for label,keys in panels.items():
            summary={}
            for cap in CAPS:
                summary[cap]={}
                for sc in SCENARIOS:
                    by_method={}
                    for m in METHODS:
                        ns=[timing["raw"][k][cap][sc][m] for k in keys]
                        assert all(len(v)==6 and min(v)>0 for v in ns)
                        by_method[m]=[median(v)/1000 for v in ns]
                    metrics={m:dict(p50=median(v),p95=quantile(v,.95)) for m,v in by_method.items()}
                    delta={}
                    for challenger,control in (("Oracle","All"),("One","All"),("Oracle","One")):
                        x=by_method[challenger]; y=by_method[control]
                        diff=[a-b for a,b in zip(x,y)]
                        rng=Random(SEED)
                        means=[sum(rng.choices(diff,k=len(keys)))/len(keys) for _ in range(2000)]
                        delta[f"{challenger}-{control}"]=dict(mean=mean(diff),ci=[quantile(means,.025),quantile(means,.975)],
                                                           wins=sum(d<0 for d in diff),ties=diff.count(0))
                    summary[cap][sc]=dict(timing_us=metrics,paired_us=delta)
            stats[fam+"_"+label]=dict(tasks=len(keys),results=summary)
    return stats


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    jobs,selection=load()
    result=audit(jobs,selection)
    store("audit.json.gz",result,args.verify)
    timing=read(HERE/"times.json.gz") if args.verify else collect(jobs,selection)
    if not args.verify:store("times.json.gz",timing,False)
    summary=agg(jobs,selection,timing)
    store("summary.json",summary,args.verify)
    print("Validated",len(jobs),"targets;",len(selection),"task blocks; cold times:",{
        k:{m:round(v["p95"],2) for m,v in p["results"]["unlimited"]["boundary"]["timing_us"].items()}
        for k,p in summary.items()},flush=True)
