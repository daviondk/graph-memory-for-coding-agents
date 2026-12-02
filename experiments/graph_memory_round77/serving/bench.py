"""Read-index cost after file-specific feasible worlds have been decoded."""
from collections import defaultdict
import gc
import gzip
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
from statistics import median
import sys
import time
import psutil

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"pins"))
from study import bitmap,bits,encode_weights,key,policies,read,save as unused,subset_table,windows

METHODS=("direct","ranked","sparse","dense")
SCENARIOS=("one","eight","all")


def digest(o):
    return sha256(json.dumps(o,separators=(",",":"),ensure_ascii=True).encode()).hexdigest()


def roster():
    data=read(HERE.parent/"pins/answers.json.gz")
    jobs={}
    for rec in data:
        if rec["family"]!="claude":continue
        for p,base,answers in rec["rows"]:
            k=digest([rec["window"],p])
            jobs[k]=(tuple(rec["window"]),p,base,answers)
    ids=sorted(jobs)[:192]
    by_window=defaultdict(list)
    for k in ids:by_window[jobs[k][0]].append(k)
    cases={}
    for w in windows():
        for mode,f,groups in policies(w):
            wk=key(w,mode)
            if wk not in by_window:continue
            maps=bitmap(w["events"],f,groups)
            _,cost=encode_weights(w["events"],groups)
            for k in by_window[wk]:
                _,p,base,answers=jobs[k]
                masks=tuple((len(cost)-1)^(b.bit_length()-1) for b in bits(maps[p]))
                pins=subset_table(bits(base))
                table=dict(zip(pins,answers))
                perm=sorted(pins,key=lambda mask:digest([k,mask]))
                queries={"one":[pins[1]],"eight":[perm[i%len(perm)] for i in range(8)],"all":pins}
                cases[k]=(masks,cost,base,queries,table,w["task"])
    assert len(cases)==192
    return cases


def answer(masks,cost,base,pins,method):
    order=lambda mask:(cost[mask],mask.bit_count(),mask)
    if method=="direct":
        return [min((m for m in masks if m&p==0),key=order,default=None) for p in pins]
    ranked=sorted(masks,key=order)
    if method=="ranked":
        return [next((m for m in ranked if not m&p),None) for p in pins]
    first={}
    for mask in ranked:
        first.setdefault(mask&base,mask)
    if method=="sparse":
        return [next((m for with_base,m in first.items() if not with_base&p),None) for p in pins]
    dimensions=list(bits(base))
    table={p:None for p in subset_table(dimensions)}
    for intersection,m in first.items():table[base^intersection]=m
    for bit in dimensions:
        for i in table:
            if i&bit:continue
            cand=table[i|bit]
            if cand is not None and (table[i] is None or order(cand)<order(table[i])):table[i]=cand
    return [table[p] for p in pins]


def pctl(values,q=.95):
    v=sorted(values)
    i,rest=divmod((len(v)-1)*round(q*100),100)
    return (v[i]+(v[min(i+1,len(v)-1)]-v[i])*rest/100)/1000


def census(cases):
    return {k:dict(task=v[-1],depth=v[2].bit_count(),worlds=len(v[0]),pins=len(v[4])) for k,v in sorted(cases.items())}


def summary(cases,timings):
    agg={}
    for panel,keys in (("all",sorted(cases)),("four_or_more",[k for k,v in cases.items() if v[2].bit_count()>=4])):
        if len(keys)<5:continue
        d={}
        for scenario in SCENARIOS:
            windows={m:{k:median(timings[k][scenario][m]) for k in keys} for m in METHODS}
            stats={m:dict(p50_us=pctl(vals.values(),.5),p95_us=pctl(vals.values()),
                          fastest=sum(v==min(windows[x][k] for x in METHODS) for k,v in vals.items()))
                   for m,vals in windows.items()}
            omitted=sorted({cases[k][-1] for k in keys})
            leave={}
            for m in ("sparse","dense"):
                deltas=[]
                for task in omitted:
                    subset=[k for k in keys if cases[k][-1]!=task]
                    if subset:deltas.append(pctl([windows[m][k] for k in subset])-pctl([windows["ranked"][k] for k in subset]))
                leave[m]=[min(deltas),max(deltas)]
            d[scenario]=dict(stats=stats,leave_one_task_out_p95_delta_us_vs_ranked=leave)
        agg[panel]=dict(n=len(keys),tasks=len({cases[k][-1] for k in keys}),cases=d)
    return agg


def run(cases):
    timetable={k:{s:{m:[] for m in METHODS} for s in SCENARIOS} for k in cases}
    process=psutil.Process()
    old=process.cpu_affinity()
    core=old[0]
    process.cpu_affinity([core])
    rng=random.Random(77017)
    seq=[(k,s) for k in sorted(cases) for s in SCENARIOS]
    orders={ks:rng.sample(METHODS,len(METHODS)) for ks in seq}
    gc_was_on=gc.isenabled()
    try:
        gc.disable()
        for rep in range(8):
            rng.shuffle(seq)
            for k,s in seq:
                masks,cost,base,queries,table,_=cases[k]
                methods=orders[k,s]
                offset=rep%4
                for m in methods[offset:]+methods[:offset]:
                    start=time.perf_counter_ns()
                    out=answer(masks,cost,base,queries[s],m)
                    elapsed=time.perf_counter_ns()-start
                    assert out==[table[p] for p in queries[s]]
                    timetable[k][s][m].append(elapsed)
    finally:
        if gc_was_on:gc.enable()
        process.cpu_affinity(old)
    return dict(cpu=core,platform=platform.platform(),python=platform.python_version(),repeats=8,times=timetable)


def stored(name,val,check):
    path=HERE/name
    raw=(json.dumps(val,sort_keys=True,separators=(",",":"))+"\n").encode()
    if check:assert raw==(gzip.decompress(path.read_bytes()) if name.endswith(".gz") else path.read_bytes())
    else:
        with path.open("xb") as file:file.write(gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw)


if __name__=="__main__":
    cases=roster()
    verify="--verify" in sys.argv
    for masks,cost,base,queries,oracle,_ in cases.values():
        for m in METHODS:
            assert answer(masks,cost,base,queries["all"],m)==[oracle[p] for p in queries["all"]]
    if verify:timed=read(HERE/"times.json.gz")
    else:
        timed=run(cases)
        stored("times.json.gz",timed,False)
    assert all(len(q)==8 and min(q)>0 for s in timed["times"].values() for d in s.values() for q in d.values())
    result=summary(cases,timed["times"])
    stored("roster.json.gz",census(cases),verify)
    stored("results.json",result,verify)
    print({k:{m:round(v["p95_us"],2) for m,v in g["stats"].items()} for k,g in result["all"]["cases"].items()})
