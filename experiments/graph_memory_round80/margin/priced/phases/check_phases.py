"""Verify the cardinality certificate and measure exact cost on observed read-separated phases."""
import argparse
from collections import Counter, defaultdict
import gc
import gzip
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import platform
from random import Random
from statistics import median,mean
import sys
import time
import psutil

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import experiment as previous
from knapsack import mask_cost,optimal_fixed_count,problems,solve
from operators import first_crossing
from study import independently_validate,pct
sys.path.insert(0,str(HERE.parents[3]/"graph_memory_round71/groups_external"))
from core import windows

SEED=803513
METHODS=("Budget","Bound","Certified")


def save(name,obj,verify):
    file=HERE/name
    raw=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        assert (gzip.decompress(file.read_bytes()) if name.endswith(".gz") else file.read_bytes())==raw,name
    else:
        with file.open("xb") as f:
            f.write(gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw)


def unit_solution(need,items):
    mask=first_crossing(1-need,[(v,j) for v,c,j in items])
    if mask is None:
        return None,None,None
    price=sum(c for v,c,j in items if mask & (1<<j))
    floor=sum(sorted(c for v,c,j in items)[:mask.bit_count()])
    return mask,price,floor


def optimized(case,method):
    leader,_,tasks=problems(case)
    out={}
    for path,(need,items) in tasks.items():
        if method=="Certified":
            mask,price,lower=unit_solution(need,items)
            if mask is None or price==lower:
                out[path]=mask
                continue
            out[path]=solve(need,items,"Budget")
        else:
            out[path]=solve(need,items,method)
    return leader,out


def examine(case):
    outputs={m:optimized(case,m) for m in METHODS}
    leader,widths,tasks=problems(case)
    for result in outputs.values():
        independently_validate(case,result)
    ref=previous.brute(case,widths,leader,tasks)
    pairs=[]
    for p,(need,items) in sorted(tasks.items()):
        masks=[outputs[m][1][p] for m in METHODS]
        prices=[None if mask is None else mask_cost(mask,widths) for mask in masks]
        unit,unit_price,lb=unit_solution(need,items)
        assert prices==[ref[p][0]]*3
        assert (unit is None)==(ref[p][1] is None)
        same=None
        if unit is not None:
            same=optimal_fixed_count(need,items,unit.bit_count(),unit_price)
            assert ref[p][1]==(unit.bit_count(),same)
            assert lb<=prices[0]<=same<=unit_price
        # Exact scalar certificates and the number of groups resolve ties independently.
        pairs.append([p,unit,unit_price,lb,prices[0],same,*masks])
    return dict(leader=leader,prices=widths,pairs=pairs)


def fixture():
    # The leader p=1 has an expensive multi-event support; the anchored rival is r=2.
    events=[(2,[1,3]),(2,[1,4]),(2,[1,5]),(1,[1]),(1,[1]),(1,[2]),(1,[2]),(3,[2,6,7])]
    case=events,224,[7,8,16]
    result=examine(case)
    pair=next(r for r in result["pairs"] if r[0]==2)
    assert pair[1]==1 and pair[2]==6 and pair[4]==2 and pair[5]==6
    assert pair[6:]==[6,6,6]
    return result


def collect(cases):
    process=psutil.Process()
    allowed=process.cpu_affinity()
    enabled=gc.isenabled()
    rng=Random(SEED)
    orders={}
    raw=defaultdict(lambda:defaultdict(list))
    for k in sorted(cases):
        orders[k]=list(permutations(METHODS))
        rng.shuffle(orders[k])
    try:
        process.cpu_affinity([allowed[-1]])
        gc.disable()
        for case in cases.values():
            for m in METHODS:
                optimized(case,m)
        for rep in range(6):
            keys=list(cases)
            rng.shuffle(keys)
            for k in keys:
                for m in orders[k][rep]:
                    start=time.perf_counter_ns()
                    val=optimized(cases[k],m)
                    elapsed=time.perf_counter_ns()-start
                    assert val[0] is not None
                    raw[k][m].append(elapsed)
    finally:
        if enabled:
            gc.enable()
        process.cpu_affinity(allowed)
    return dict(seed=SEED,ns=raw,cpu=allowed[-1],os=platform.platform())


def aggregate(rows,timing):
    out={}
    for run in ("3","4"):
        by=defaultdict(list)
        for k,r in rows.items():
            if r["run"]==run:
                by[r["task"]].append((k,r))
        blocks=[]
        exemplars=[]
        for task,windows_ in sorted(by.items()):
            counts=Counter()
            times=defaultdict(list)
            for k,r in windows_:
                counts["windows"]+=1
                counts["multi_windows"]+=r["multi"]
                for m,v in timing["ns"][k].items():
                    assert len(v)==6 and min(v)>0
                    times[m].append(median(v)/1000)
                for p,mask,u,lb,opt,at_k,*w in r["data"]["pairs"]:
                    counts["rivals"]+=1
                    if opt is None:
                        continue
                    counts["reachable"]+=1
                    counts["unit_subopt"]+=u>opt
                    counts["strict_count"]+=at_k>opt
                    counts["certified"]+=lb==u
                    category="multi" if r["multi"] else "single"
                    counts["reachable_"+category]+=1
                    counts["unit_subopt_"+category]+=u>opt
                    if u>opt:
                        exemplars.append(dict(window=k,rival=p,unit_price=u,exact=opt,best_unit_price=at_k,
                                              unit_mask=mask,optimal_mask=w[0]))
            blocks.append((counts,{m:mean(v) for m,v in times.items()}))
        rng=Random(SEED)
        bs=[]
        dt=[]
        for i in range(5000):
            sample=rng.choices(blocks,k=len(blocks))
            denom=sum(c["reachable"] for c,t in sample)
            if denom:
                bs.append(sum(c["unit_subopt"] for c,t in sample)/denom)
            dt.append(mean(t["Certified"]-t["Budget"] for c,t in sample))
        total=sum((c for c,t in blocks),Counter())
        out[run]=dict(tasks=len(blocks),counts=total,affected_tasks=sum(c["unit_subopt"]>0 for c,t in blocks),
                      distinct_reachable_tasks=sum(c["reachable"]>0 for c,t in blocks),
                      ci=[pct(bs,.025),pct(bs,.975)] if bs else None,
                      ci_certified_minus_budget_us=[pct(dt,.025),pct(dt,.975)],
                      time_us={m:dict(mean=mean(t[m] for c,t in blocks),p95=pct([t[m] for c,t in blocks],.95)) for m in METHODS},
                      examples=sorted(exemplars,key=lambda r:(r["exact"]-r["unit_price"],r["window"],r["rival"]))[:8])
    return out


def main(verify):
    cases={}
    rows={}
    for run in ("3","4"):
        for w in windows(run):
            uid=run+"-"+w["session"]+"-"+str(w["stop"])
            blocks=w["blocks"]
            case=w["events"],blocks[-1],blocks[:-1]
            cases[uid]=case
            rows[uid]=dict(task=w["task"],run=run,multi=any(g.bit_count()>1 for g in blocks[:-1]),data=examine(case))
    assert Counter(row["run"] for row in rows.values())=={"3":435,"4":451}
    save("fixture.json",fixture(),verify)
    save("answers.json.gz",rows,verify)
    if verify:
        times=json.loads(gzip.decompress((HERE/"times.json.gz").read_bytes()))
    else:
        times=collect(cases)
        save("times.json.gz",times,False)
    summary=aggregate(rows,times)
    save("summary.json",summary,verify)
    for k,v in summary.items():
        print(k,{name:x for name,x in v.items() if name!="examples"})


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
