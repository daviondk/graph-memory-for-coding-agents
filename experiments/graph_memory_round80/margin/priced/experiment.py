"""Verify interchangeable weighted plans and quantify the price of counting source groups."""
import argparse
from collections import defaultdict
import gc
import gzip
import json
from pathlib import Path
import platform
from random import Random
from statistics import median,mean
import sys
import time
import psutil

from knapsack import mask_cost,optimal_fixed_count,problems,run
import study as unit
from operators import packed

HERE=Path(__file__).resolve().parent
SEED=803419
METHODS=("Budget","Bound")


def store(name,obj,verify):
    raw=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    file=HERE/name
    if verify:
        old=file.read_bytes()
        assert (gzip.decompress(old) if name.endswith(".gz") else old)==raw,name
    else:
        with file.open("xb") as f:
            f.write(gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw)


def brute(case,widths,leader,rivals):
    best={p:[None,None] for p in rivals}
    for mask in range(1,1<<len(case[2])):
        keys=unit.independent(case,mask)
        price=mask_cost(mask,widths)
        for p,key in keys.items():
            if p==leader or (leader in keys and key<=keys[leader]):
                continue
            row=best[p]
            if row[0] is None or price<row[0]:
                row[0]=price
            pair=mask.bit_count(),price
            if row[1] is None or pair<row[1]:
                row[1]=pair
    return best


def check(case,meta):
    leader,widths,tasks=problems(case)
    outputs={m:run(case,m) for m in (*METHODS,"Greedy")}
    old=packed(case)
    for result in outputs.values():
        unit.independently_validate(case,result)
        assert old[0]==result[0]==leader
    ref=brute(case,widths,leader,tasks) if len(widths)<=8 else None
    limited=meta["panel"]!="synthetic" or len(widths)<=16
    cases={}
    for p,(need,items) in tasks.items():
        masks={m:out[1][p] for m,out in outputs.items()}
        masks["Unit"]=old[1][p]
        costs={m:None if mask is None else mask_cost(mask,widths) for m,mask in masks.items()}
        assert len({c is None for c in costs.values()})==1
        exact=costs["Budget"]
        assert exact==costs["Bound"]
        same=None
        if exact is not None:
            assert exact<=min(costs["Unit"],costs["Greedy"])
            if limited:
                same=optimal_fixed_count(need,items,masks["Unit"].bit_count(),costs["Unit"])
                assert exact<=same<=costs["Unit"]
        if ref is not None:
            cost,fixed=ref[p]
            assert exact==cost and (fixed is None or fixed==(masks["Unit"].bit_count(),same))
        cases[p]=dict(masks=masks,costs=costs,best_at_min_count=same)
    return dict(**meta,widths=widths,leader=leader,files=cases)


def collect(cases,records):
    proc=psutil.Process()
    allowed=proc.cpu_affinity()
    enabled=gc.isenabled()
    rng=Random(SEED)
    orders={}
    for uid in cases:
        order=[METHODS,tuple(reversed(METHODS))]*3
        rng.shuffle(order)
        orders[uid]=order
    raw=defaultdict(lambda:defaultdict(list))
    try:
        proc.cpu_affinity([allowed[-1]])
        gc.disable()
        for case in cases.values():
            for m in METHODS:
                run(case,m)
        for ix in range(6):
            keys=list(cases)
            rng.shuffle(keys)
            for k in keys:
                for m in orders[k][ix]:
                    start=time.perf_counter_ns()
                    val=run(cases[k],m)
                    elapsed=time.perf_counter_ns()-start
                    assert val[1]=={p:v["masks"][m] for p,v in records[k]["files"].items()}
                    raw[k][m].append(elapsed)
    finally:
        if enabled:
            gc.enable()
        proc.cpu_affinity(allowed)
    return dict(ns=raw,cpu=allowed[-1],os=platform.platform(),seed=SEED)


def summarize(rows,times):
    panels=defaultdict(list)
    for k,item in sorted(rows.items()):
        panels[item["panel"]+"/"+item["family"]].append(k)
        if item["panel"]=="natural" and len(item["widths"])>=9:
            panels["natural-long/"+item["family"]].append(k)
    output={}
    for name,ids in panels.items():
        den=[]
        changes=[]
        strict=[]
        greedy=[]
        absolute=[]
        count_only=[]
        for k in ids:
            possible=[v for v in rows[k]["files"].values() if v["costs"]["Budget"] is not None]
            den.append(len(possible))
            changes.append(sum(v["costs"]["Unit"]>v["costs"]["Budget"] for v in possible))
            greedy.append(sum(v["costs"]["Greedy"]>v["costs"]["Budget"] for v in possible))
            strict.append(sum(v["best_at_min_count"] is not None and v["best_at_min_count"]>v["costs"]["Budget"] for v in possible))
            absolute.extend(v["costs"]["Unit"]-v["costs"]["Budget"] for v in possible)
            count_only.extend(v["best_at_min_count"]-v["costs"]["Budget"] for v in possible if v["best_at_min_count"] is not None)
        rng=Random(SEED)
        bs=[]
        for _ in range(5000):
            chosen=rng.choices(range(len(ids)),k=len(ids))
            d=sum(den[i] for i in chosen)
            if d:
                bs.append(sum(changes[i] for i in chosen)/d)
        timing={}
        for m in METHODS:
            vals=[median(times["ns"][k][m])/1000 for k in ids]
            timing[m]=dict(mean=mean(vals),p50=median(vals),p95=unit.pct(vals,.95))
        output[name]=dict(tasks=len(ids),pairs=sum(len(rows[i]["files"]) for i in ids),
                          reachable=sum(den),reachable_tasks=sum(b>0 for b in den),
                          suboptimal_unit=sum(changes),unit_affected_tasks=sum(b>0 for b in changes),
                          more_groups_required=sum(strict) if count_only else None,
                          suboptimal_ratio=sum(greedy),max_extra=max(absolute,default=0),
                          max_extra_any_min_count=max(count_only,default=None),sum_extra=sum(absolute),
                          fraction_ci=[unit.pct(bs,.025),unit.pct(bs,.975)] if bs else None,
                          boot_nonempty=len(bs),times_us=timing)
    return output


def main(verify):
    cases,meta=unit.panels()
    records={k:check(c,meta[k]) for k,c in cases.items()}
    store("answers.json.gz",records,verify)
    if verify:
        times=unit.read(HERE/"times.json.gz")
    else:
        times=collect(cases,records)
        store("times.json.gz",times,False)
    assert set(times["ns"])==set(cases)
    assert all(len(v)==6 and min(v)>0 for row in times["ns"].values() for v in row.values())
    stats=summarize(records,times)
    store("results.json",stats,verify)
    print("Pricing",len(records),"panels",len(stats),stats["short/moatless"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
