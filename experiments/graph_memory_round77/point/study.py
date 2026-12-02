"""Paired cold timings, exhaustive descendant-state oracle and task-level sensitivity."""
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import permutations
from math import lcm
from pathlib import Path
from random import Random
from statistics import median
import gc
import gzip
import json
import platform
import sys
import time
import psutil

from prune import ARMS, Coupled, EXP, HERE, Projected, choose, engine

R75=EXP/"graph_memory_round75"
FILES=(R75/"cold/roster.json.gz",R75/"transfer/roster.json.gz")
SEED=770519


def read(path):
    raw=Path(path).read_bytes()
    return json.loads(gzip.decompress(raw) if Path(path).suffix==".gz" else raw)


def save(name,data,verify):
    path=HERE/name
    raw=(json.dumps(data,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
    if verify:
        assert raw==(gzip.decompress(path.read_bytes()) if path.suffix==".gz" else path.read_bytes()),name
    else:
        with path.open("xb") as f:
            f.write(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


def panel():
    primary=[dict(row,family="Claude") for row in read(FILES[0])]
    transfer=[dict(row,sha=row["key"]) for row in read(FILES[1])]
    assert all(not w["issue_overlap_Claude"] for w in transfer)
    full=primary+transfer
    assert Counter(w["family"] for w in full)=={"Claude":76,"moatless":138,"codestory":10}
    assert len({w["sha"] for w in full})==224
    return full


def args(w):
    return [w[k] for k in ("events","fixed","groups","target")]


def truth(es,fixed,groups,p):
    scale=lcm(*(den for den,_ in es))
    n=1<<len(groups)
    best=None
    feasible=bytearray(n)
    for mask in range(n):
        removed=sum(g for j,g in enumerate(groups) if mask & (1<<j))
        assert not fixed&removed
        score=Counter(); last={}; cost=0
        for seq,(den,paths) in enumerate(es):
            if removed & (1<<seq):
                cost+=len(paths)
            else:
                for pos,file in enumerate(paths):
                    score[file]+=scale//den
                    last[file]=(seq,-pos)
        ordering=sorted(score,key=lambda f:(score[f],last[f]),reverse=True)
        if ordering[1:2]==[p]:
            feasible[mask]=1
            q=(cost,mask.bit_count(),mask)
            if best is None or q<best:
                best=q
    # Propagate success to every ancestor in the withdrawal lattice.
    for mask in range(n-1,0,-1):
        if feasible[mask]:
            bits=mask
            while bits:
                bit=bits&-bits
                feasible[mask^bit]=1
                bits^=bit
    return best,feasible


def audit(rows):
    out=[]
    previous={v["sha"]:v["answer"] for v in read(EXP/"graph_memory_round76/astar/correctness.json.gz")}
    for w in rows:
        a=args(w)
        answer,feasible=truth(*a)
        if w["family"]=="Claude":
            assert (None if answer is None else list(answer))==previous[w["sha"]]
        world=engine.World(*a)
        prices=engine.prices(a[0],a[2])
        box=Projected(world,prices); coupled=Coupled(world,prices); scored=Counter()
        for mask,live_solution in enumerate(feasible):
            projection=world.movable[world.p]&~mask
            i=box.rejected(projection); c=coupled.rejected(projection)
            assert not i or c
            assert not (c and live_solution), (w["sha"],mask)
            scored.update(worlds=1,dead=int(not live_solution),box=int(i),coupled=int(c),extra=int(c and not i))
        counters={}
        for arm in ARMS:
            cnt=Counter()
            choose(arm,cnt)
            witness=engine.solve(*a,"dijkstra_late",cnt)
            assert witness==answer,(w["sha"],arm,witness,answer)
            counters[arm]=cnt
        out.append(dict(id=w["sha"],family=w["family"],task=w["task"],answer=answer,world_stats=scored,stats=counters))
    choose("L")
    return out


def timed(panel,rows):
    process=psutil.Process()
    allowed=process.cpu_affinity()
    enabled=gc.isenabled()
    process.cpu_affinity([allowed[-1]])
    meta=dict(affinity=process.cpu_affinity(),python=sys.version,os=platform.platform(),seed=SEED,
              timer_resolution_ns=time.get_clock_info("perf_counter").resolution*1e9,
              sources={p.relative_to(EXP).as_posix():sha256(p.read_bytes()).hexdigest() for p in FILES})
    raw=[]
    try:
        cases=[(w["sha"],args(w),v["answer"]) for w,v in zip(panel,rows,strict=True)]
        for seq,a,answer in cases:
            for arm in ARMS:
                choose(arm)
                assert engine.solve(*a,"dijkstra_late")==answer
        rng=Random(SEED)
        orders={}
        for seq,_,_ in cases:
            order=list(permutations(ARMS)); rng.shuffle(order)
            order2=list(permutations(ARMS)); rng.shuffle(order2)
            orders[seq]=order+order2
        meta["cpu_load_before"]=psutil.cpu_percent(interval=.15)
        gc.disable()
        for rep in range(12):
            rng.shuffle(cases)
            for seq,a,answer in cases:
                for arm in orders[seq][rep]:
                    choose(arm)
                    start=time.perf_counter_ns()
                    val=engine.solve(*a,"dijkstra_late")
                    ns=time.perf_counter_ns()-start
                    assert val==answer and ns>0
                    raw.append([rep,seq,arm,ns])
    finally:
        if enabled:
            gc.enable()
        process.cpu_affinity(allowed)
        choose("L")
    meta["cpu_load_after"]=psutil.cpu_percent(interval=.15)
    return dict(raw=raw,metadata=meta)


def p95(vals):
    v=sorted(vals)
    j,r=divmod((len(v)-1)*95,100)
    return v[j]+r*(v[min(j+1,len(v)-1)]-v[j])/100


def aggregate(rows,log):
    timings=defaultdict(list)
    for rep,q,m,t in log["raw"]:
        assert len(timings[q,m])==rep
        timings[q,m].append(t/1000)
    assert all(len(rr)==12 for rr in timings.values()) and len(timings)==224*3
    us={k:median(rr) for k,rr in timings.items()}
    def group(part):
        cnt={m:Counter() for m in ARMS}; n=len(part)
        for row in part:
            for m in ARMS:
                cnt[m].update(row["stats"][m])
        result=dict(queries=n,tasks=len({w["task"] for w in part}),algorithms={})
        for m in ARMS:
            v=[us[w["id"],m] for w in part]
            result["algorithms"][m]=dict(p50_us=median(v) if n else None,p95_us=p95(v) if n else None,
                counters=cnt[m],max_queue=max((w["stats"][m].get("peak_queue",0) for w in part),default=0))
        result["comparisons"]={}
        for other in ("L","I"):
            wins=[w for w in part if w["stats"]["C"].get("expanded",0)<w["stats"][other].get("expanded",0)]
            differences=[us[w["id"],"C"]-us[w["id"],other] for w in part]
            result["comparisons"][other]=dict(fewer_expanded=len(wins),tasks_fewer=len({w["task"] for w in wins}),
                more_expanded=sum(w["stats"]["C"].get("expanded",0)>w["stats"][other].get("expanded",0) for w in part),
                faster=sum(d<0 for d in differences),median_paired_us=median(differences) if n else None)
        return result
    by_family={}
    for fam in ("Claude","moatless","codestory"):
        part=[w for w in rows if w["family"]==fam]
        ext=Counter()
        for w in part:
            ext.update(w["world_stats"])
        task_ids={w["task"] for w in part}
        loo=[]
        for t in sorted(task_ids):
            subset=[w for w in part if w["task"]!=t]
            loo.append(p95([us[w["id"],"C"] for w in subset])-p95([us[w["id"],"L"] for w in subset]))
        by_family[fam]=dict(all=group(part),after_shortcuts=group([w for w in part if not w["stats"]["L"].get("shortcut")]),
            exhaustive=ext,loocv=dict(min_delta_us=min(loo),max_delta_us=max(loo),n_faster=sum(x<0 for x in loo),tasks=len(loo)),
            answers=dict(already=sum(w["answer"] is not None and w["answer"][1]==0 for w in part),
                         reachable_nontrivial=sum(w["answer"] is not None and w["answer"][1]>0 for w in part)))
    return by_family


if __name__=="__main__":
    verify="--verify" in sys.argv
    data=panel()
    checked=audit(data)
    if verify:
        timing=read(HERE/"timings.json.gz")
    else:
        assert not any((HERE/f).exists() for f in ("correctness.json.gz","timings.json.gz","results.json"))
        timing=timed(data,checked)
    results=aggregate(checked,timing)
    save("correctness.json.gz",checked,verify); save("timings.json.gz",timing,verify); save("results.json",results,verify)
    for family,result in results.items():
        print(family,result["exhaustive"], {k:round(s["p95_us"],2) for k,s in result["all"]["algorithms"].items()})
