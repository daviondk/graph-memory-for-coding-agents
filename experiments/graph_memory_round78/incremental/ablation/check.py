"""Representation-matched warm stream versus two fresh builders; independent reference in parent."""
from collections import defaultdict
from hashlib import sha256
from math import lcm
from pathlib import Path
from random import Random
from statistics import median, mean
import argparse
import gc
import platform
import sys
import time
import tracemalloc

import psutil

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import study
from stream import Maintained, Rebuild


class Replay:
    def __init__(self):
        self.events=[]

    def append(self,event):
        self.events.append(event)

    def query(self,target):
        index=Maintained()
        for row in self.events:
            index.append(row)
        return index.query(target)


class Batch(Replay):
    def query(self,target):
        es=self.events
        state=Maintained()
        scale=lcm(*(den for den,_ in es))
        final=len(es)-1
        for seq,(den,paths) in enumerate(es):
            weight=scale//den
            state.weights.append(weight)
            state.costs.append(max(1,len(paths)))
            state.positions+=len(paths)
            group_bit=1<<seq if seq<final else 0
            changes=[]
            for pos,path in enumerate(paths):
                k=state.ids.get(path)
                if k is None:
                    k=len(state.scores)
                    state.ids[path]=k
                    state.scores.append(0)
                    state.marks.append(0)
                    state.movable.append(0)
                mark=1<<(state.positions-pos-1)
                state.scores[k]+=weight
                state.marks[k]|=mark
                state.movable[k]|=group_bit
                changes.append((k,mark))
            state.changes.append(changes)
        return state.query(target)


SEED=780602
ARMS={"C":Rebuild,"B":Batch,"R":Replay,"I":Maintained}


def sigs():
    return dict(study.sums(),**{f.relative_to(study.EXP).as_posix():sha256(f.read_bytes()).hexdigest() for f in
           (HERE/"check.py",HERE/"PROTOCOL_RU.md",HERE.parent/"prefixes.json.gz",HERE.parent/"timings.json.gz")})


def schedule(data):
    rng=Random(SEED)
    keys=sorted((uid,m) for uid in data for m in study.MODES)
    sequence=["CBRI","BICR","IRBC","RCIB"]
    orders={}
    for k in keys:
        v=sequence+[s[::-1] for s in sequence]
        rng.shuffle(v)
        orders[k]=v
    for rep in range(8):
        rng.shuffle(keys)
        for uid,m in keys:
            yield rep,uid,m,orders[uid,m][rep]


def setup():
    data=study.panel()
    reference=study.ordinary_cases(data)
    assert reference==study.get(HERE.parent/"prefixes.json.gz")
    study.PLANS.update(ARMS)
    exp={}
    for uid,c in data.items():
        for m in study.MODES:
            a=[r["answer"] for r in reference[uid]["prefixes"]]
            exp[uid,m]=a if m=="each" else a[-1:]
            for method in ARMS:
                assert study.run(method,c,m)==exp[uid,m]
    return data,exp


def measure(data,exp):
    proc=psutil.Process(); allowed=proc.cpu_affinity(); gc_was_on=gc.isenabled()
    proc.cpu_affinity([allowed[-1]])
    raw=[];peaks=[]
    try:
        meta=dict(affinity=proc.cpu_affinity(),python=sys.version,os=platform.platform(),seed=SEED,
                  timer_resolution_ns=time.get_clock_info("perf_counter").resolution*1e9,
                  load_before=psutil.cpu_percent(interval=.15))
        gc.disable()
        for rep,uid,m,order in schedule(data):
            times=[]
            for arm in order:
                start=time.perf_counter_ns()
                ans=study.run(arm,data[uid],m)
                ns=time.perf_counter_ns()-start
                assert ans==exp[uid,m]
                times.append(ns)
            raw.append([rep,uid,m,order,*times])
        meta["load_after"]=psutil.cpu_percent(interval=.15)
        for uid,c in data.items():
            for m in study.MODES:
                p={}
                for arm in ARMS:
                    tracemalloc.start(1)
                    try:
                        assert study.run(arm,c,m)==exp[uid,m]
                        _,p[arm]=tracemalloc.get_traced_memory()
                    finally:
                        tracemalloc.stop()
                peaks.append([uid,m,p])
    finally:
        if gc_was_on:
            gc.enable()
        proc.cpu_affinity(allowed)
    return dict(raw=raw,metadata=meta,peak_bytes=peaks,digests=sigs())


def summary(data,exp,logs):
    assert sigs()==logs["digests"]
    ts=defaultdict(list)
    peaks={(u,m):q for u,m,q in logs["peak_bytes"]}
    assert len(peaks)==len(logs["peak_bytes"])==len(data)*2
    for (rep,uid,m,order,*ns),expected in zip(logs["raw"],schedule(data),strict=True):
        assert (rep,uid,m,order)==expected and len(ns)==4 and min(ns)>0
        for arm,v in zip(order,ns,strict=True):
            ts[uid,m,arm].append(v)
    by={}
    for fam in sorted({c["family"] for c in data.values()}):
        ids=[u for u,c in data.items() if c["family"]==fam]
        group={}
        for m in study.MODES:
            plans={s:[median(ts[u,m,s])/1000/len(exp[u,m]) for u in ids] for s in ARMS}
            effects={}
            for arm in ("B","R","C"):
                x,y=plans[arm],plans["I"]
                d=[new-base for base,new in zip(x,y)]
                loo=[study.p95(y[:j]+y[j+1:])-study.p95(x[:j]+x[j+1:]) for j in range(len(x))]
                effects[arm]=dict(I_faster=sum(v<0 for v in d),tied=sum(v==0 for v in d),
                      mean_delta=mean(d),mean_delta_ci=study.bootstrap(d),loo_p95_delta=[min(loo),max(loo)])
            group[m]=dict(timing_us={s:{"p50":median(v),"p95":study.p95(v)} for s,v in plans.items()},
                          I_minus=effects,peak_python_bytes_p95={s:study.p95([peaks[u,m][s] for u in ids]) for s in ARMS})
        by[fam]=group
    return dict(families=by,blocks=len(logs["raw"]),repeats=8)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--out",type=Path,default=HERE)
    args=parser.parse_args()
    paths=[args.out/n for n in ("timings.json.gz","summary.json")]
    if not args.verify:
        assert not any(p.exists() for p in paths)
    data,exp=setup()
    logs=study.get(paths[0]) if args.verify else measure(data,exp)
    result=summary(data,exp,logs)
    if args.verify:
        assert result==study.get(paths[1])
    else:
        args.out.mkdir(parents=True,exist_ok=True)
        for path,obj in zip(paths,(logs,result),strict=True):
            study.write(path,obj)
    print("Paired streams:",result["blocks"])
    for fam,d in result["families"].items():
        print(fam,[(m,d[m]["timing_us"],d[m]["I_minus"]["B"]) for m in study.MODES])


if __name__=="__main__":
    main()
