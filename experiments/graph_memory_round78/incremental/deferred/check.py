"""Paired matched replay of lazy and immediate graph writes; no solver sees upcoming reads."""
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
from policy import ARMS,HERE
sys.path.insert(0,str(HERE.parent))
import study

SEED=780603
MODES=("none","first","last","each","irregular")


def sigs():
    return dict(study.sums(),**{f.relative_to(study.EXP).as_posix():sha256(f.read_bytes()).hexdigest() for f in
           (HERE/"check.py",HERE/"policy.py",HERE/"PROTOCOL_RU.md",HERE.parent/"prefixes.json.gz")})


def read_at(uid,h,depth,m):
    if h<2:return False
    if m=="none":return False
    if m=="first":return h==2
    if m=="last":return h==depth
    if m=="each":return True
    assert m=="irregular"
    return sha256(f"R78-defer|{uid}|{h}".encode()).digest()[0]<96


def build_streams():
    data=study.panel()
    reference=study.ordinary_cases(data)
    assert reference==study.get(HERE.parent/"prefixes.json.gz")
    streams={};answers={};work={}
    for uid,c in data.items():
        events,targets=c["events"],c["targets"]
        source={r["h"]:r for r in reference[uid]["prefixes"]}
        for m in MODES:
            q=[(event,target if read_at(uid,h,len(events),m) else None)
               for h,(event,target) in enumerate(zip(events,targets,strict=True),start=1)]
            expected=[];reads=[];total_mentions=0;last=0;batch_mentions=batch_events=0
            d=ARMS["D"]()
            for h,(event,target) in enumerate(q,start=1):
                d.append(event)
                assert len(d.pending)==h-last
                assert (len(d.index.changes) if d.index is not None else 0)==last
                assert all(a is b for a,b in zip(d.pending,events[last:h],strict=True))
                total_mentions+=len(event[1])
                if target is not None:
                    assert source[h]["target"]==target
                    packed=source[h]["answer"]
                    expected.append(None if packed is None else tuple(packed))
                    assert d.query(target)==expected[-1]
                    reads.append(h);last=h
                    assert len(d.index.changes)==h and d.index.dropped==0 and not d.pending
                    batch_events+=h;batch_mentions+=total_mentions
            tail_mentions=sum(len(v[1]) for v in events[last:])
            stats=dict(events=len(events),mentions=total_mentions,reads=len(reads),tail_events=len(events)-last,
                       tail_mentions=tail_mentions,B_builds=len(reads),B_indexed_events=batch_events,
                       B_indexed_mentions=batch_mentions,E_indexed_events=len(events),E_indexed_mentions=total_mentions,
                       D_builds=int(bool(reads)),D_indexed_events=last,D_indexed_mentions=total_mentions-tail_mentions)
            k=(uid,m);streams[k]=q;answers[k]=expected;work[k]=stats
            for arm in ARMS:
                assert run(arm,q)==expected
    return data,streams,answers,work


def run(method,stream):
    state=ARMS[method]()
    answers=[]
    for event,target in stream:
        state.append(event)
        if target is not None:
            answers.append(state.query(target))
    return answers


def diagnostic(method,stream):
    state=ARMS[method]()
    longest=None;answers=[]
    for event,target in stream:
        state.append(event)
        if target is not None:
            start=time.perf_counter_ns()
            ans=state.query(target)
            elapsed=time.perf_counter_ns()-start
            answers.append(ans)
            longest=max(longest or 0,elapsed)
    return answers,longest


def schedule(keys):
    rng=Random(SEED)
    keys=sorted(keys)
    orders={}
    for k in keys:
        v=["".join(row) for row in permutations("EBD")]
        rng.shuffle(v)
        orders[k]=v
    for rep in range(6):
        rng.shuffle(keys)
        for uid,m in keys:
            yield rep,uid,m,orders[uid,m][rep]


def measure(streams,answers):
    proc=psutil.Process();allowed=proc.cpu_affinity();gc_was_on=gc.isenabled()
    proc.cpu_affinity([allowed[-1]])
    raw=[];split=[];peaks=[]
    try:
        meta=dict(affinity=proc.cpu_affinity(),python=sys.version,os=platform.platform(),seed=SEED,
                  timer_resolution_ns=time.get_clock_info("perf_counter").resolution*1e9,
                  load_before=psutil.cpu_percent(interval=.15))
        gc.disable()
        for rep,uid,m,order in schedule(streams):
            times=[];q=streams[uid,m]
            for arm in order:
                start=time.perf_counter_ns()
                ans=run(arm,q)
                ns=time.perf_counter_ns()-start
                assert ans==answers[uid,m]
                times.append(ns)
            raw.append([rep,uid,m,order,*times])
        meta["load_after"]=psutil.cpu_percent(interval=.15)
        for rep,uid,m,order in schedule(streams):
            if rep>=3:break
            row=[]
            for arm in order:
                ans,longest=diagnostic(arm,streams[uid,m])
                assert ans==answers[uid,m]
                row.append(longest)
            split.append([rep,uid,m,order,*row])
        for (uid,m),q in streams.items():
            p={}
            for arm in ARMS:
                tracemalloc.start(1)
                try:
                    assert run(arm,q)==answers[uid,m]
                    _,p[arm]=tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
            peaks.append([uid,m,p])
    finally:
        if gc_was_on:gc.enable()
        proc.cpu_affinity(allowed)
    return dict(raw=raw,metadata=meta,peak_bytes=peaks,longest_read_ns=split,digests=sigs())


def summary(data,streams,work,logs):
    current=sigs()
    recorded=logs["digests"]
    source=(HERE/"check.py").relative_to(study.EXP).as_posix()
    if current[source]!=recorded[source]:
        # The archived collection used integer histogram keys in its in-memory summary.
        # Keep that exact program independently checkable and retain its original timing receipt.
        import gzip
        archived=gzip.decompress((HERE/"collection-source.py.gz").read_bytes())
        assert sha256(archived).hexdigest()==recorded[source]
        current[source]=recorded[source]
    assert current==recorded
    ts=defaultdict(list);ready=defaultdict(list)
    peaks={(u,m):q for u,m,q in logs["peak_bytes"]}
    assert len(peaks)==len(logs["peak_bytes"])==len(streams)
    schedule_rows=list(schedule(streams))
    for (rep,uid,m,order,*ns),expected in zip(logs["raw"],schedule_rows,strict=True):
        assert (rep,uid,m,order)==expected and len(ns)==3 and min(ns)>0
        for arm,v in zip(order,ns,strict=True):
            ts[uid,m,arm].append(v)
    for (rep,uid,m,order,*ns),expected in zip(logs["longest_read_ns"],[r for r in schedule_rows if r[0]<3],strict=True):
        assert (rep,uid,m,order)==expected and len(ns)==3
        assert all((n is None)==(work[uid,m]["reads"]==0) for n in ns)
        for arm,v in zip(order,ns,strict=True):
            if v is not None:
                ready[uid,m,arm].append(v/1000)
    by={}
    for fam in sorted({c["family"] for c in data.values()}):
        ids=[u for u,c in data.items() if c["family"]==fam]
        group={}
        for m in MODES:
            plans={s:[median(ts[u,m,s])/1000 for u in ids] for s in ARMS}
            effects={}
            for arm in ("B","E"):
                x,y=plans[arm],plans["D"]
                d=[new-base for base,new in zip(x,y)]
                loo=[study.p95(y[:j]+y[j+1:])-study.p95(x[:j]+x[j+1:]) for j in range(len(x))]
                effects[arm]=dict(D_faster=sum(v<0 for v in d),tied=sum(v==0 for v in d),mean_delta=mean(d),
                                  mean_delta_ci=study.bootstrap(d),loo_p95_delta=[min(loo),max(loo)])
            active=[u for u in ids if work[u,m]["reads"]]
            total={k:sum(work[u,m][k] for u in ids) for k in next(iter(work.values()))}
            group[m]=dict(timing_us={s:{"p50":median(v),"p95":study.p95(v)} for s,v in plans.items()},work=total,
                          reads_per_task={str(k):v for k,v in sorted(Counter(work[u,m]["reads"] for u in ids).items())},
                          D_minus=effects,peak_python_bytes_p95={s:study.p95([peaks[u,m][s] for u in ids]) for s in ARMS},
                          longest_read_us_p95={s:study.p95([median(ready[u,m,s]) for u in active]) if active else None
                                               for s in ARMS})
        by[fam]=group
    return dict(families=by,blocks=len(logs["raw"]),diagnostic_blocks=len(logs["longest_read_ns"]),repeats=6)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--out",type=Path,default=HERE)
    args=parser.parse_args()
    paths=[args.out/n for n in ("timings.json.gz","summary.json")]
    if not args.verify:assert not any(p.exists() for p in paths)
    data,streams,exp,work=build_streams()
    logs=study.get(paths[0]) if args.verify else measure(streams,exp)
    result=summary(data,streams,work,logs)
    if args.verify:
        assert result==study.get(paths[1])
    else:
        args.out.mkdir(parents=True,exist_ok=True)
        for path,obj in zip(paths,(logs,result),strict=True):
            study.write(path,obj)
    print("Paired streams:",result["blocks"])
    for fam,d in result["families"].items():
        print(fam,d["irregular"]["timing_us"],d["irregular"]["D_minus"])


if __name__=="__main__":
    main()
