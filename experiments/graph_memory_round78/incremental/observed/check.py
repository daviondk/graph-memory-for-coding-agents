"""Paired exact graph queries triggered by observed file reads on one ancestral path per task."""
from collections import Counter,defaultdict
from hashlib import sha256
from itertools import permutations
from pathlib import Path
from random import Random
from statistics import median,mean
import argparse
import gc
import platform
import sys
import time
import tracemalloc

import psutil
from project import HERE,EXP,panel,sources,hash_file
sys.path.insert(0,str(HERE.parent))
import study
sys.path.insert(0,str(HERE.parent/"deferred"))
from policy import ARMS

SEED=780604


def sigs():
    paths=[HERE/"check.py",HERE/"project.py",HERE/"PROTOCOL_RU.md",HERE.parent/"deferred/policy.py"]
    return dict(study.sums(),**sources(),**{f.relative_to(EXP).as_posix():hash_file(f) for f in paths})


class Service:
    def __init__(self,arm):
        self.state=ARMS[arm]()
        self.seen=set()
        self.cache={}

    def write(self,fs):
        self.seen.update(fs)
        self.cache.clear()
        self.state.append((len(fs),fs))

    def read(self,target):
        if target not in self.seen:
            return ("missing",None)
        if target not in self.cache:
            self.cache[target]=self.state.query(target)
        return ("visible",self.cache[target])


def replay(arm,operations,diagnostic=False):
    svc=Service(arm);ans=[];longest=None
    for op,x in operations:
        if op=="w":
            svc.write(x)
        elif diagnostic:
            start=time.perf_counter_ns()
            item=svc.read(x)
            elapsed=time.perf_counter_ns()-start
            ans.append(item);longest=max(longest or 0,elapsed)
        else:
            ans.append(svc.read(x))
    return ans,longest


def ground(streams):
    result={};expect={}
    for (f,uid),stream in streams.items():
        events=[];answers=[];seen_query=set();last=0;snapshots=set()
        gold=[];counts=Counter(stream["counts"])
        counts["tasks"]=1
        for op,x in stream["ops"]:
            if op=="w":
                events.append((len(x),x))
                counts["searches"]+=1;counts["mentions"]+=len(x)
                continue
            h=len(events)
            counts["reads"]+=1;snapshots.add(h)
            visible=any(x in fs for _,fs in events)
            if not visible:
                item=("missing",None)
                counts["missing"]+=1
                counts["missing_before_first_search"]+=not h
            else:
                # The reference reconstructs all rational ranks independently on every observed read.
                value=study.oracle(events,x)
                item=("visible",value)
                counts["unreachable" if value is None else "changed" if value[0] else "initial"]+=1
                counts["oracle_worlds"]+=1<<(h-1)
                if (h,x) in seen_query:
                    counts["cached_visible_reads"]+=1
                else:
                    counts["solver_reads"]+=1;counts["B_indexed_events"]+=h
                    counts["B_indexed_mentions"]+=sum(len(s) for _,s in events)
                    last=h
                seen_query.add((h,x))
            answers.append(item)
            gold.append([h,x,item[0],None if item[1] is None else list(item[1])])
        counts["D_indexed_events"]=last
        counts["D_indexed_mentions"]=sum(len(s) for _,s in events[:last])
        counts["E_indexed_events"]=len(events)
        counts["E_indexed_mentions"]=sum(len(s) for _,s in events)
        counts["tail_events"]=len(events)-last
        counts["tail_mentions"]=sum(len(s) for _,s in events[last:])
        counts["tasks_with_no_reads"]=int(not answers)
        counts["tasks_with_reads"]=int(bool(answers))
        counts["tasks_with_no_search"]=int(not events)
        counts["tasks_with_solver"]=int(bool(seen_query))
        counts["distinct_read_prefixes"]=len(snapshots)
        record=dict(family=f,uid=uid,observations=gold,counts=dict(counts),section=stream["section"],nodes=stream["nodes"])
        result[f,uid]=record
        expect[f,uid]=answers
        for arm in ARMS:
            assert replay(arm,stream["ops"])[0]==answers
    return result,expect


def schedule(keys):
    rng=Random(SEED)
    keys=sorted(keys)
    orders={}
    for q in keys:
        v=["".join(row) for row in permutations("EBD")]
        rng.shuffle(v)
        orders[q]=v
    for rep in range(6):
        rng.shuffle(keys)
        for f,uid in keys:
            yield rep,f,uid,orders[f,uid][rep]


def measure(streams,reference):
    proc=psutil.Process();allowed=proc.cpu_affinity();gc_was_on=gc.isenabled()
    proc.cpu_affinity([allowed[-1]])
    raw=[];split=[];peaks=[]
    try:
        meta=dict(affinity=proc.cpu_affinity(),python=sys.version,os=platform.platform(),seed=SEED,
                  timer_resolution_ns=time.get_clock_info("perf_counter").resolution*1e9,
                  load_before=psutil.cpu_percent(interval=.15))
        gc.disable()
        for rep,f,uid,order in schedule(streams):
            times=[];q=streams[f,uid]["ops"]
            for arm in order:
                start=time.perf_counter_ns()
                ans,_=replay(arm,q)
                ns=time.perf_counter_ns()-start
                assert ans==reference[f,uid]
                times.append(ns)
            raw.append([rep,f,uid,order,*times])
        meta["load_after"]=psutil.cpu_percent(interval=.15)
        for rep,f,uid,order in schedule(streams):
            if rep>=3:break
            row=[]
            for arm in order:
                ans,longest=replay(arm,streams[f,uid]["ops"],True)
                assert ans==reference[f,uid]
                row.append(longest)
            split.append([rep,f,uid,order,*row])
        for (f,uid),q in streams.items():
            p={}
            for arm in ARMS:
                tracemalloc.start(1)
                try:
                    assert replay(arm,q["ops"])[0]==reference[f,uid]
                    _,p[arm]=tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
            peaks.append([f,uid,p])
    finally:
        if gc_was_on:gc.enable()
        proc.cpu_affinity(allowed)
    return dict(raw=raw,metadata=meta,peak_bytes=peaks,longest_read_ns=split,digests=sigs())


def summary(streams,records,excluded,logs):
    assert sigs()==logs["digests"]
    ts=defaultdict(list);ready=defaultdict(list)
    peaks={(f,u):q for f,u,q in logs["peak_bytes"]}
    assert len(peaks)==len(logs["peak_bytes"])==len(streams)
    schedule_rows=list(schedule(streams))
    for (rep,f,u,order,*ns),expected in zip(logs["raw"],schedule_rows,strict=True):
        assert (rep,f,u,order)==expected and len(ns)==3 and min(ns)>0
        for arm,v in zip(order,ns,strict=True):
            ts[f,u,arm].append(v)
    for (rep,f,u,order,*ns),expected in zip(logs["longest_read_ns"],[r for r in schedule_rows if r[0]<3],strict=True):
        assert (rep,f,u,order)==expected and len(ns)==3
        assert all((n is None)==(not records[f,u]["observations"]) for n in ns)
        for arm,v in zip(order,ns,strict=True):
            if v is not None:ready[f,u,arm].append(v/1000)
    by={}
    for f in sorted({k[0] for k in streams}):
        ids=[u for family,u in streams if f==family]
        plans={s:[median(ts[f,u,s])/1000 for u in ids] for s in ARMS}
        effects={}
        for arm in ("B","E"):
            x,y=plans[arm],plans["D"]
            d=[new-base for base,new in zip(x,y)]
            loo=[study.p95(y[:j]+y[j+1:])-study.p95(x[:j]+x[j+1:]) for j in range(len(x))]
            effects[arm]=dict(D_faster=sum(v<0 for v in d),tied=sum(v==0 for v in d),mean_delta=mean(d),
                              mean_delta_ci=study.bootstrap(d),loo_p95_delta=[min(loo),max(loo)])
        active=[u for u in ids if records[f,u]["observations"]]
        counts=Counter()
        for u in ids:counts.update(records[f,u]["counts"])
        by[f]=dict(timing_us={s:{"p50":median(v),"p95":study.p95(v)} for s,v in plans.items()},work=dict(counts),
                   D_minus=effects,peak_python_bytes_p95={s:study.p95([peaks[f,u][s] for u in ids]) for s in ARMS},
                   longest_read_us_p95={s:study.p95([median(ready[f,u,s]) for u in active]) if active else None
                                        for s in ARMS})
    return dict(families=by,blocks=len(logs["raw"]),diagnostic_blocks=len(logs["longest_read_ns"]),
                repeats=6,no_observable_chain=excluded)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--out",type=Path,default=HERE)
    args=parser.parse_args()
    paths=[args.out/n for n in ("projection.json.gz","answers.json.gz","timings.json.gz","summary.json")]
    if not args.verify:assert not any(p.exists() for p in paths)
    streams,excluded=panel();records,expect=ground(streams)
    projection=[dict(family=f,uid=u,**p) for (f,u),p in sorted(streams.items())]
    answers=[r for _,r in sorted(records.items())]
    logs=study.get(paths[2]) if args.verify else measure(streams,expect)
    out=summary(streams,records,excluded,logs)
    if args.verify:
        assert all(a==study.get(p) for a,p in zip((projection,answers,out),(paths[0],paths[1],paths[3]),strict=True))
    else:
        args.out.mkdir(parents=True,exist_ok=True)
        for path,obj in zip(paths,(projection,answers,logs,out),strict=True):study.write(path,obj)
    print("Paired streams:",out["blocks"],"unobservable",len(excluded))
    for f,v in out["families"].items():print(f,v["work"],v["timing_us"],v["D_minus"])


if __name__=="__main__":
    main()
