"""Paired cold-query and isolated-constructor measurements with all-world replay."""
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
from random import Random
from statistics import median
import gc
import gzip
import json
from math import lcm
import platform
import sys
import time
import tracemalloc

import psutil
from sparse_world import DenseWorld, SparseWorld, HERE, engine
sys.path.insert(0,str(HERE.parent))
import study as parent

ARMS={"L":DenseWorld,"S":SparseWorld}
SEED=770520


def write(name,data,verify):
    raw=(json.dumps(data,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
    file=HERE/name
    if verify:
        assert raw==(gzip.decompress(file.read_bytes()) if file.suffix==".gz" else file.read_bytes())
    else:
        with file.open("xb") as f:
            f.write(gzip.compress(raw,mtime=0) if file.suffix==".gz" else raw)


def check_worlds(w):
    es,fixed,groups,p=parent.args(w)
    dense=DenseWorld(es,fixed,groups,p); sparse=SparseWorld(es,fixed,groups,p)
    look=[(name,dense.index.ids[name],sparse.ids[name]) for name in dense.index.names]
    scale=lcm(*(den for den,_ in es))
    sums=[fixed]
    for g in groups:
        sums += [old|g for old in sums]
    masks=list(range(len(sums)))
    Random(w["sha"]).shuffle(masks)
    for mask in masks:
        dense.move(mask); sparse.move(mask)
        active=sums[(len(sums)-1)^mask]
        scores=Counter(); last={}
        for i,(den,files) in enumerate(es):
            if active & (1<<i):
                for pos,f in enumerate(files):
                    scores[f]+=scale//den
                    last[f]=(i,-pos)
        actual=sorted(scores,key=lambda f:(scores[f],last[f]),reverse=True)
        for file,d,s in look:
            assert scores[file]==dense.scores[d]==sparse.scores[s]
        original=[f for f,d,s in sorted(look,key=lambda t:dense.keys[t[1]],reverse=True) if dense.keys[d]]
        new=[f for f,d,s in sorted(look,key=lambda t:sparse.keys[t[2]],reverse=True) if sparse.keys[s]]
        assert original==actual==new
    slots=len(look)*(1+len(groups))
    observed=sum(len({f for i,(_,files) in enumerate(es) if g&(1<<i) for f in files}) for g in [fixed,*groups])
    return len(masks),slots,observed


def check(rows):
    test=dict(sha="unequal-width",events=[(7,["x","z"]),(3,["y","x","q"]),(9,["x","q"]),(5,["y","q","x"])],
              fixed=8,groups=[5,2],target="q")
    synthetic=check_worlds(test)[0]
    prior={r["id"]:r["answer"] for r in parent.read(HERE.parent/"correctness.json.gz")}
    out=[]
    try:
        for w in rows:
            world_count,slots,observed=check_worlds(w)
            reference=prior[w["sha"]]
            stats=[]
            a=parent.args(w)
            for cls in ARMS.values():
                engine.World=cls
                cnt=Counter()
                answer=engine.solve(*a,"dijkstra_late",cnt)
                assert (list(answer) if answer is not None else None)==reference
                stats.append(cnt)
            assert stats[0]==stats[1],(w["sha"],stats)
            out.append(dict(id=w["sha"],task=w["task"],family=w["family"],answer=reference,
                            worlds=world_count,slots=slots,observed=observed,stats=stats[0]))
    finally:
        engine.World=DenseWorld
    return out,synthetic


def bench(rows,checked):
    cases=[(w["sha"],parent.args(w),r["answer"]) for w,r in zip(rows,checked,strict=True)]
    timings=[]; peaks={}
    process=psutil.Process(); allowed=process.cpu_affinity(); gc_was_on=gc.isenabled()
    process.cpu_affinity([allowed[-1]])
    meta=dict(affinity=process.cpu_affinity(),python=sys.version,os=platform.platform(),seed=SEED,
              timer_resolution_ns=time.get_clock_info("perf_counter").resolution*1e9,
              sources={p.name+"@"+p.parent.name:sha256(p.read_bytes()).hexdigest() for p in parent.FILES})
    try:
        for key,a,answer in cases:
            for cls in ARMS.values():
                engine.World=cls
                engine.solve(*a,"dijkstra_late")
        rng=Random(SEED)
        orders={}
        for key,_,_ in cases:
            for block in ("query","constructor"):
                order=[("L","S"),("S","L")]*6
                rng.shuffle(order)
                orders[key,block]=order
        blocks=["query","constructor"]
        rng.shuffle(blocks)
        meta["block_order"]=blocks
        meta["load_before"]=psutil.cpu_percent(interval=.15)
        gc.disable()
        for block in blocks:
            for rep in range(12):
                rng.shuffle(cases)
                for key,a,answer in cases:
                    for m in orders[key,block][rep]:
                        cls=ARMS[m]
                        engine.World=cls
                        if block=="constructor":
                            start=time.perf_counter_ns()
                            state=cls(*a)
                            duration=time.perf_counter_ns()-start
                            assert state.keys[state.p]>0
                            del state
                        else:
                            start=time.perf_counter_ns()
                            result=engine.solve(*a,"dijkstra_late")
                            duration=time.perf_counter_ns()-start
                            assert (None if result is None else list(result))==answer
                        timings.append([block,rep,key,m,duration])
        meta["load_after"]=psutil.cpu_percent(interval=.15)
        for key,a,answer in cases:
            pairs={}
            for m,cls in ARMS.items():
                engine.World=cls
                tracemalloc.start(1)
                try:
                    result=engine.solve(*a,"dijkstra_late")
                    _,peak=tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                pairs[m]=peak
            peaks[key]=pairs
    finally:
        if gc_was_on:
            gc.enable()
        process.cpu_affinity(allowed)
        engine.World=DenseWorld
    return dict(raw=timings,metadata=meta,peak_bytes=peaks)


def summarize(rows,logs,synthetic):
    per=defaultdict(list)
    for stage,rep,key,arm,ns in logs["raw"]:
        assert len(per[stage,key,arm])==rep
        per[stage,key,arm].append(ns/1000)
    assert len(per)==224*4 and all(len(rr)==12 for rr in per.values())
    us={k:median(rr) for k,rr in per.items()}
    def group(part):
        summ={}
        for stage in ("query","constructor","peak_bytes"):
            vectors={}
            for arm in ARMS:
                vectors[arm]=[logs["peak_bytes"][r["id"]][arm] if stage=="peak_bytes" else us[stage,r["id"],arm]
                              for r in part]
            lo,new=vectors["L"],vectors["S"]
            summ[stage]=dict(L_p50=median(lo),S_p50=median(new),L_p95=parent.p95(lo),S_p95=parent.p95(new),
                             lower=sum(s<l for l,s in zip(lo,new)),same=sum(s==l for l,s in zip(lo,new)),
                             median_difference=median(s-l for l,s in zip(lo,new)))
        return summ
    ans={}
    for fam in ("Claude","moatless","codestory"):
        part=[r for r in rows if r["family"]==fam]
        active=[r for r in part if not r["stats"].get("shortcut")]
        tasks={r["task"] for r in part}
        loo=[]
        for t in sorted(tasks):
            keep=[r for r in part if r["task"]!=t]
            loo.append(parent.p95([us["query",r["id"],"S"] for r in keep])-parent.p95([us["query",r["id"],"L"] for r in keep]))
        ans[fam]=dict(queries=len(part),tasks=len(tasks),all=group(part),after_shortcuts=group(active),
            worlds=sum(r["worlds"] for r in part),possible_pairs=sum(r["slots"] for r in part),
            observed_pairs=sum(r["observed"] for r in part),counters=sum((Counter(r["stats"]) for r in part),Counter()),
            leave_one_task_out=dict(minimum_delta_us=min(loo),maximum_delta_us=max(loo),faster=sum(d<0 for d in loo)))
    return dict(synthetic_worlds=synthetic,by_family=ans)


if __name__=="__main__":
    verify="--verify" in sys.argv
    rows=parent.panel()
    checked,synthetic=check(rows)
    if verify:
        logs=parent.read(HERE/"timings.json.gz")
    else:
        assert not any((HERE/f).exists() for f in ("correctness.json.gz","timings.json.gz","results.json"))
        logs=bench(rows,checked)
    out=summarize(checked,logs,synthetic)
    write("correctness.json.gz",checked,verify); write("timings.json.gz",logs,verify); write("results.json",out,verify)
    for fam,data in out["by_family"].items():
        print(fam,data["all"],data["leave_one_task_out"])
