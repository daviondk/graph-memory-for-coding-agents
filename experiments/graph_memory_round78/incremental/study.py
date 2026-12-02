"""Paired stream replay. --verify uses stored times, replays all answers and recomputes metrics."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
from math import ceil, lcm
from pathlib import Path
from random import Random
from statistics import median, mean
import gc
import gzip
import json
import platform
import sys
import time
import tracemalloc

import psutil
from stream import HERE, EXP, Maintained, Rebuild, SparseWorld, engine

SOURCES = [EXP/"graph_memory_round75/cold/roster.json.gz", EXP/"graph_memory_round75/transfer/roster.json.gz"]
CODE = [HERE/"stream.py", HERE/"study.py", HERE/"PROTOCOL_RU.md", Path(sys.modules["sparse_world"].__file__),
        Path(engine.__file__), Path(sys.modules["search"].__file__), Path(sys.modules["plans"].__file__)]
SEED = 780601
PLANS = {"C":Rebuild, "I":Maintained}
MODES = ("each","last")


def get(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def write(path, data):
    raw = (json.dumps(data, sort_keys=True, separators=(",",":"),allow_nan=False)+"\n").encode()
    with path.open("xb") as file:
        file.write(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


def sums():
    return {f.relative_to(EXP).as_posix():sha256(f.read_bytes()).hexdigest() for f in SOURCES+CODE}


def panel():
    pick = {}
    for src in SOURCES:
        for w in get(src):
            family = w.get("family","Claude"); task=w["task"]; key=(family,task)
            uid = w.get("key",w.get("sha"))
            priority = (-len(w["events"]),uid)
            if key not in pick or priority < pick[key][0]:
                pick[key] = (priority,w["events"])
    out={}
    for (family,task),((neglen,uid),events) in sorted(pick.items()):
        targets=[]; pool={}; prefix=events[:10]
        for den,row in prefix:
            assert den>=len(row)>0 and len(set(row))==len(row)
            for f in row:
                if f not in pool:
                    pool[f]=sha256(f"R78-stream|{family}|{task}|{f}".encode()).digest()
            targets.append(min(pool,key=lambda f:(pool[f],f)))
        assert len(prefix)>=2
        out[uid]=dict(family=family,task=task,events=prefix,targets=targets,uncapped=-neglen)
    return out


def oracle(events,target):
    # Rebuild from scratch in exact rational arithmetic; never invoke either implementation.
    fractions=[Fraction(1,den) for den,_ in events]
    best=None
    for mask in range(1 << (len(events)-1)):
        score={}; last={}; cost=0
        for seq,(_,row) in enumerate(events):
            if (mask>>seq)&1:
                cost += max(1,len(row))
                continue
            for pos,f in enumerate(row):
                score[f]=score.get(f,0)+fractions[seq]
                last[f]=(seq,-pos)
        ranking=sorted(score,key=lambda f:(score[f],last[f]),reverse=True)
        if ranking[1:2]==[target]:
            answer=(cost,mask.bit_count(),mask)
            if best is None or answer<best:
                best=answer
    return best


def run(method, case, mode):
    state=PLANS[method]()
    answers=[]
    for h,(event,target) in enumerate(zip(case["events"],case["targets"],strict=True),start=1):
        state.append(event)
        if h>=2 and (mode=="each" or h==len(case["events"])):
            result=state.query(target)
            answers.append(list(result) if result is not None else None)
    return answers


def truths(case):
    records=[]
    for h in range(2,len(case["events"])+1):
        es=case["events"][:h];p=case["targets"][h-1]
        answer=oracle(es,p)
        reference=engine.solve(es,1 << (h-1),[1<<i for i in range(h-1)],p,"dijkstra_late")
        assert reference==answer
        records.append(dict(h=h,target=p,answer=list(answer) if answer is not None else None))
    for mode in MODES:
        expected=[r["answer"] for r in records] if mode=="each" else [records[-1]["answer"]]
        for arm in PLANS:
            assert run(arm,case,mode)==expected
    return records


def structure(case, mode):
    # Counts of input mentions read into an index, old last-event memberships promoted,
    # and direct writes to the fixed-file table, excluding Dijkstra and Python allocations.
    es=case["events"]; sizes=[len(row) for _,row in es]
    reads=[h for h in range(2,len(es)+1) if mode=="each" or h==len(es)]
    scale=1; touched=set(); old_scores=old_weights=0
    for i,(den,row) in enumerate(es):
        new=lcm(scale,den)
        if new!=scale:
            old_scores+=len(touched);old_weights+=i
        scale=new;touched.update(row)
    return dict(queries=len(reads),events=len(es),C_build_mentions=sum(sum(sizes[:h]) for h in reads),
                I_build_mentions=sum(sizes),I_promoted_mentions=sum(sizes[:-1]),
                I_make_pinned_mentions=sum(sizes[h-1] for h in reads),
                I_score_rescales=old_scores,I_weight_rescales=old_weights)


def ordinary_cases(data):
    typ=Counter(r["family"] for r in data.values())
    assert typ=={"Claude":36,"moatless":78,"codestory":8}
    engine.World=SparseWorld
    cases={
        "nonmonotone-den":dict(events=[(5,[2,1]),(3,[3,2]),(7,[1]),(2,[1,3])],targets=[1,1,1,1]),
        "single-file":dict(events=[(1,[7]),(3,[7]),(1,[7])],targets=[7,7,7]),
        "change-target-and-ties":dict(events=[(2,[7,3]),(2,[3,8]),(2,[8,7]),(2,[8,3])],targets=[7,3,7,8]),
    }
    for case in cases.values():
        truths(case)
    return {k:dict(family=c["family"],task_hash=sha256(c["task"].encode()).hexdigest(),
                   uncapped=c["uncapped"],prefixes=truths(c),work={m:structure(c,m) for m in MODES})
            for k,c in data.items()}


def schedule(data):
    rng=Random(SEED)
    keys=sorted((uid,m) for uid in data for m in MODES)
    orders={}
    for k in keys:
        v=["CI","IC"]*3
        rng.shuffle(v)
        orders[k]=v
    for rep in range(6):
        rng.shuffle(keys)
        for uid,m in keys:
            yield rep,uid,m,orders[uid,m][rep]


def measure(data, audit):
    proc=psutil.Process(); allowed=proc.cpu_affinity(); gc_was_on=gc.isenabled()
    proc.cpu_affinity([allowed[-1]])
    raw=[]; peaks=[]
    try:
        # Warm bytecode and both physical plans. Stream state is fresh per workload.
        expected={}
        for uid,c in data.items():
            for m in MODES:
                v=[r["answer"] for r in audit[uid]["prefixes"]]
                if m=="last":
                    v=v[-1:]
                expected[uid,m]=v
                for arm in PLANS:
                    assert run(arm,c,m)==v
        meta=dict(affinity=proc.cpu_affinity(),python=sys.version,os=platform.platform(),seed=SEED,
                  timer_resolution_ns=time.get_clock_info("perf_counter").resolution*1e9,
                  load_before=psutil.cpu_percent(interval=.15))
        gc.disable()
        for rep,uid,m,order in schedule(data):
            times=[]
            for arm in order:
                start=time.perf_counter_ns()
                answer=run(arm,data[uid],m)
                ns=time.perf_counter_ns()-start
                assert answer==expected[uid,m]
                times.append(ns)
            raw.append([rep,uid,m,order,*times])
        meta["load_after"]=psutil.cpu_percent(interval=.15)
        for uid,c in data.items():
            for m in MODES:
                values={}
                for arm in PLANS:
                    tracemalloc.start(1)
                    try:
                        assert run(arm,c,m)==expected[uid,m]
                        _,values[arm]=tracemalloc.get_traced_memory()
                    finally:
                        tracemalloc.stop()
                peaks.append([uid,m,values])
    finally:
        if gc_was_on:
            gc.enable()
        proc.cpu_affinity(allowed)
    return dict(metadata=meta,digests=sums(),raw=raw,peak_bytes=peaks)


def p95(values):
    return sorted(values)[ceil(len(values)*.95)-1]


def bootstrap(x):
    rng=Random(SEED)
    samples=sorted(mean(rng.choices(x,k=len(x))) for _ in range(5000))
    return [samples[124],samples[4874]]


def summary(data,audit,logs):
    assert sums()==logs["digests"]
    schedule_rows=list(schedule(data))
    assert len(logs["raw"])==len(schedule_rows)
    times=defaultdict(list)
    peaks={(uid,m):v for uid,m,v in logs["peak_bytes"]}
    assert len(peaks)==len(logs["peak_bytes"])==len(data)*len(MODES)
    for (rep,uid,m,order,ns1,ns2),expected in zip(logs["raw"],schedule_rows,strict=True):
        assert (rep,uid,m,order)==expected and ns1>0 and ns2>0
        for arm,val in zip(order,(ns1,ns2),strict=True):
            times[uid,m,arm].append(val)
    by={}
    for fam in sorted({c["family"] for c in data.values()}):
        ids=[uid for uid,c in data.items() if c["family"]==fam]
        group={"tasks":len(ids),"capped":sum(data[k]["uncapped"]>10 for k in ids)}
        for m in MODES:
            work=sum((Counter(audit[u]["work"][m]) for u in ids),Counter())
            plans={}
            for arm in PLANS:
                plans[arm]=[median(times[u,m,arm])/1000/audit[u]["work"][m]["queries"] for u in ids]
            x,y=plans["C"],plans["I"]
            diff=[b-a for a,b in zip(x,y)]
            loo=[p95(y[:j]+y[j+1:])-p95(x[:j]+x[j+1:]) for j in range(len(ids))]
            status=Counter()
            for u in ids:
                rs=audit[u]["prefixes"] if m=="each" else audit[u]["prefixes"][-1:]
                for rec in rs:
                    a=rec["answer"]
                    status["unreachable" if a is None else ("initial" if a[0]==0 else "changed")]+=1
            group[m]=dict(status=status,work=work,timing_us={a:dict(p50=median(v),p95=p95(v)) for a,v in plans.items()},
                          I_faster_tasks=sum(d<0 for d in diff),I_tied_tasks=sum(d==0 for d in diff),
                          I_minus_C_mean_us=mean(diff),I_minus_C_bootstrap95_us=bootstrap(diff),
                          I_minus_C_p95_leave_one_task_out_us=[min(loo),max(loo)],
                          peak_python_bytes_p95={arm:p95([peaks[u,m][arm] for u in ids]) for arm in PLANS})
        by[fam]=group
    return dict(families=by,full_prefixes=sum(len(r["prefixes"]) for r in audit.values()),
                worlds=sum(1<<(p["h"]-1) for r in audit.values() for p in r["prefixes"]),
                paired_timing_blocks=len(logs["raw"]),repeats=6)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--out",type=Path,default=HERE)
    args=parser.parse_args()
    root=args.out
    paths=[root/n for n in ("prefixes.json.gz","timings.json.gz","summary.json")]
    if not args.verify:
        assert not any(p.exists() for p in paths)
    data=panel();audit=ordinary_cases(data)
    if args.verify:
        assert get(paths[0])==audit
        logs=get(paths[1]);out=summary(data,audit,logs)
        assert get(paths[2])==out
    else:
        logs=measure(data,audit);out=summary(data,audit,logs)
        root.mkdir(parents=True,exist_ok=True)
        for path, obj in zip(paths,(audit,logs,out),strict=True):
            write(path,obj)
    print("prefixes",out["full_prefixes"],"worlds",out["worlds"],"pairs",out["paired_timing_blocks"])
    for fam,o in out["families"].items():
        print(fam,o["tasks"],[(m,o[m]["timing_us"],o[m]["I_minus_C_bootstrap95_us"]) for m in MODES])


if __name__=="__main__":
    main()
