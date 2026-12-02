"""Balanced first-query microbenchmark. Validate outside the timed interval."""
import argparse
from collections import Counter
import gc
import os
import platform
import random
from statistics import median
import sys
import time
import psutil
from panel75 import HERE,digest,read,save,select
from plans import ARMS,query,verify

def seq(args):
    return [args[k] for k in ("events","fixed","groups","target")]
def pct(vals,p):
    vals=sorted(vals);at=(len(vals)-1)*p;lo=int(at)
    return vals[lo]+(at-lo)*(vals[min(lo+1,len(vals)-1)]-vals[lo])
def assess():
    raw=read("times.json.gz");rows=read("correctness.json.gz");runs=raw["times"]
    assert len(runs)==6*len(rows)*len(ARMS)
    table={}
    for row in rows:
        key=row["sha"];table[key]={a:[] for a in ARMS}
    for _,key,mode,ns in runs:table[key][mode].append(ns/1000)
    assert all(len(times)==6 for group in table.values() for times in group.values())
    def aggregate(sub):
        cases=[table[r["sha"]] for r in sub]
        out={a:[median(v[a]) for v in cases] for a in ARMS}
        summary={a:dict(p50_us=median(v),p95_us=pct(v,.95),mean_us=sum(v)/len(v)) for a,v in out.items()}
        pd=[x-y for x,y in zip(out["directed"],out["cardinality"])]
        states={a:sum(r["stats"][a].get("tested",0) for r in sub) for a in ("directed","cardinality")}
        return dict(n=len(sub),timing=summary,paired_directed_minus_cardinality_us=dict(p50=median(pd),p95=pct(pd,.95),
                    wins=sum(d<0 for d in pd),ties=sum(d==0 for d in pd),losses=sum(d>0 for d in pd)),additional_world_tests=states)
    groups={"all":rows}
    for r in rows:
        status="already_second" if r["distance"]==0 else "unreachable" if r["distance"] is None else "changeable"
        for label in [r["gband"],r["mode"],status,"common_shortcut" if r["shortcut"] else "not_resolved_by_shortcut"]:
            groups.setdefault(label,[]).append(r)
    return dict(panels={g:aggregate(v) for g,v in groups.items()},queries=len(rows),
                distinct_tasks=len({r["task"] for r in rows}),windows=len({(r["run"],r["session"],r["stop"]) for r in rows}),
                total_oracle_worlds=sum(1<<r["g"] for r in rows),distance_counts=dict(Counter(str(r["distance"]) for r in rows)),
                roster=digest((HERE/"roster.json.gz").read_bytes()),timing_sha=digest((HERE/"times.json.gz").read_bytes()),
                correctness_sha=digest((HERE/"correctness.json.gz").read_bytes()))
def run_test():
    assert not (HERE/"times.json.gz").exists(),"preserve original raw timings; regenerate in a separate folder"
    panel=read("roster.json.gz");assert panel==json_roundtrip(select())
    cpu=psutil.Process();allowed=cpu.cpu_affinity();cpu.cpu_affinity([allowed[-1]])
    raw=[];checks=[]
    try:
        # Warm the interpreter and prove correctness once for each query independently.
        gold={}
        for w in panel:
            inputs=seq(w);stats={};answers={}
            for arm in ARMS:
                stat=Counter();answers[arm]=query(*inputs,arm,stat);stats[arm]=dict(stat)
            a=verify(w,answers);gold[w["sha"]]=answers
            c=stats["cardinality"];shortcut=bool(c.get("already_second") or c.get("elementary_impossible"))
            checks.append(dict(sha=w["sha"],run=w["run"],mode=w["mode"],session=w["session"],task=w["task"],
                  stop=w["stop"],target=w["target"],h=len(w["events"]),g=len(w["groups"]),gband=w["gband"],
                  shortcut=shortcut,distance=a,masks=answers,stats=stats))
        rng=random.Random(750429)
        orders={}
        for w in panel:
            modes=list(ARMS);rng.shuffle(modes);orders[w["sha"]]=modes
        load0=psutil.cpu_percent(interval=.15)
        was_gc=gc.isenabled();gc.disable()
        try:
            for rep in range(6):
                order=panel.copy();rng.shuffle(order)
                for w in order:
                    inp=seq(w);key=w["sha"];cycle=orders[key];off=rep%len(cycle)
                    for m in cycle[off:]+cycle[:off]:
                        t0=time.perf_counter_ns()
                        ans=query(*inp,m)
                        elapsed=time.perf_counter_ns()-t0
                        assert ans==gold[key][m]
                        raw.append([rep,key,m,elapsed])
        finally:
            if was_gc:gc.enable()
        load1=psutil.cpu_percent(interval=.15)
        save("correctness.json.gz",checks)
        save("times.json.gz",dict(times=raw,metadata=dict(python=sys.version,os=platform.platform(),cpu=platform.processor(),
             allowed=allowed,affinity=cpu.cpu_affinity(),system_cpu_percent_snapshots=[load0,load1],
             timer=time.get_clock_info("perf_counter").implementation,resolution_ns=time.get_clock_info("perf_counter").resolution*1e9,
             seed=750429,gc_disabled_while_timing=True,protocol_sha=digest((HERE/"PROTOCOL_RU.md").read_bytes()),
             implementation={f:digest((HERE/f).read_bytes()) for f in ("plans.py","bench.py","panel75.py")})))
    finally:cpu.cpu_affinity(allowed)
    out=assess();save("results.json",out)
    print(out["panels"]["all"],flush=True)
def json_roundtrip(v):
    import json
    return json.loads(json.dumps(v))
if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--verify",action="store_true");args=cli.parse_args()
    if args.verify:
        checks=read("correctness.json.gz");panel=read("roster.json.gz");assert panel==json_roundtrip(select())
        for w,r in zip(panel,checks,strict=True):
            answers={a:query(*seq(w),a) for a in ARMS}
            assert answers==r["masks"] and verify(w,answers)==r["distance"]
        assert assess()==read("results.json");print("Verified",len(checks),"independent cold queries.")
    else:run_test()
