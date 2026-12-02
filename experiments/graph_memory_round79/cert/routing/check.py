"""Evaluate the frozen cardinality router and contrast with per-query optimal measured plans."""
import argparse
from collections import Counter
import gc
from hashlib import sha256
import json
from pathlib import Path
import platform
from random import Random
from statistics import median, mean
import sys
import time

import psutil

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"relative"))
import check as relative_study
from comparisons import PLANS
from operators import sort_or_cohort
study=relative_study.study
SEED=790516
SRC=study.EXP/"graph_memory_round75/transfer/roster.json.gz"
GROUPS=("single","changed","all","last")
BASES=tuple(PLANS)


def choose(paths):
    return "Relative" if len(paths)==1 else "All"


def route(case,paths):
    return PLANS[choose(paths)](case,paths)


METHODS={**PLANS,"Route":route}


def prepare():
    jobs,selection=study.load()
    old={jobs[k][2] for k in selection if jobs[k][1]!="claude"}
    roster={}
    for w in study.read(SRC):
        if w["task"] in old or w["issue_overlap_Claude"] or len(w["groups"])>8:continue
        key=(w["family"],w["task"])
        h=sha256(("R79-router/"+w["key"]).encode()).hexdigest()
        if key not in roster or h<roster[key][0]:
            roster[key]=h,w
    assert Counter(f for f,t in roster)=={"moatless":73,"codestory":7}
    requests={}
    receipt={}
    for (fam,task),(h,w) in sorted(roster.items()):
        ev,fixed,groups,target=(w[k] for k in ("events","fixed","groups","target"))
        case=ev,fixed,groups,target
        scalar=sort_or_cohort(ev,fixed,groups,False)
        names=sorted(scalar)
        worlds=1<<len(groups)
        current=1<<(worlds-1)
        batches=dict(single=[target],changed=[p for p in names if scalar[p] and not scalar[p]&current],
                     all=names,last=list(dict.fromkeys(ev[-1][1])))
        uid=w["key"]
        receipt[uid]=dict(family=fam,task_sha256=study.digest(task),R73=w["known_issue_R73_external"],
                          groups=len(groups),events=len(ev),scenarios={})
        for sc,paths in batches.items():
            if not paths:
                assert sc=="changed"
                continue
            ref={p:scalar[p] for p in paths}
            for impl in METHODS.values():assert impl(case,paths)==ref,(uid,sc)
            receipt[uid]["scenarios"][sc]=dict(files=len(paths),plan=choose(paths),
                           digest=study.digest([[p,format(v,"x")] for p,v in ref.items()]))
            requests[uid,sc]=(case,paths,ref)
    return dict(archive_sha256=sha256(SRC.read_bytes()).hexdigest(),windows=receipt),requests


def collect(requests):
    rng=Random(SEED)
    keys=list(requests)
    orders={}
    for key in keys:
        schedules=[]
        for _ in range(2):
            methods=list(METHODS)
            rng.shuffle(methods)
            shifts=list(range(4));rng.shuffle(shifts)
            schedules.extend([methods[i:]+methods[:i] for i in shifts])
        orders[key]=schedules
    proc=psutil.Process()
    allowed=proc.cpu_affinity()
    enabled=gc.isenabled()
    raw={}
    try:
        proc.cpu_affinity([allowed[0]]);gc.disable()
        for case,paths,ref in requests.values():
            for impl in METHODS.values():assert impl(case,paths)==ref
        for rep in range(8):
            rng.shuffle(keys)
            for key in keys:
                uid,sc=key
                case,paths,ref=requests[key]
                row=raw.setdefault(uid,{}).setdefault(sc,{})
                for m in orders[key][rep]:
                    start=time.perf_counter_ns()
                    val=METHODS[m](case,paths)
                    elapsed=time.perf_counter_ns()-start
                    assert val==ref and elapsed>0
                    row.setdefault(m,[]).append(elapsed)
    finally:
        if enabled:gc.enable()
        proc.cpu_affinity(allowed)
    return dict(raw=raw,cpu=allowed[0],seed=SEED,python=platform.python_version(),platform=platform.platform())


def paired(xs):
    rng=Random(SEED)
    boot=[sum(rng.choices(xs,k=len(xs)))/len(xs) for _ in range(2000)]
    q=study.quantile
    return dict(mean=mean(xs),ci=[q(boot,.025),q(boot,.975)],upper95=q(boot,.95),
                wins=sum(v<0 for v in xs),ties=xs.count(0))


def compile_panel(rows):
    # Rows are one task each; the equal mixture averages two queries BEFORE task resampling.
    times={m:[r[m] for r in rows] for m in (*METHODS,"Ideal")}
    metrics={m:dict(mean=mean(vals),p50=median(vals),p95=study.quantile(vals,.95)) for m,vals in times.items()}
    contrast={m:paired([r["Route"]-r[m] for r in rows]) for m in (*BASES,"Ideal")}
    regret=[r["Selected"]-r["Ideal"] for r in rows]
    return dict(tasks=len(rows),times_us=metrics,paired_route_minus_us=contrast,
                selection=dict(query_misses=sum(r["misses"] for r in rows),queries=sum(r["queries"] for r in rows),
                               mean_regret_us=mean(regret),p95_regret_us=study.quantile(regret,.95),
                               mean_measured_minus_selected_us=mean(r["Route"]-r["Selected"] for r in rows)))


def analyze(timing,windows,retro):
    results={}
    pools={}
    for k,item in sorted(windows.items()):
        family=item["family"];pools.setdefault(family,{})
        block={}
        for sc,meta in item["scenarios"].items():
            durations=timing["raw"][k][sc]
            expected=6 if retro else 8
            assert set(durations)==(set(BASES) if retro else set(METHODS))
            row={}
            for m,rep in durations.items():
                ns=rep["ns"] if retro else rep
                assert len(ns)==expected and min(ns)>0
                row[m]=median(ns)/1000
            row["Ideal"]=min(row[m] for m in BASES)
            name="Relative" if meta["files"]==1 else "All"
            row["Selected"]=row[name]
            if not retro:assert meta["plan"]==name
            if retro:row["Route"]=row["Selected"]
            row["queries"]=1
            row["misses"]=int(row["Selected"]>row["Ideal"])
            block[sc]=row
        mixed={m:(block["all"][m]+block["single"][m])/2 for m in (*METHODS,"Ideal","Selected")}
        for m in ("queries","misses"):mixed[m]=block["all"][m]+block["single"][m]
        block["equal_single_all"]=mixed
        for sc,row in block.items():pools[family].setdefault(sc,[]).append(row)
    for family,groups in pools.items():
        results[family]={sc:compile_panel(rows) for sc,rows in groups.items()}
    return results


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,default=HERE)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    args.out.mkdir(exist_ok=True,parents=True)
    audit,requests=prepare()
    relative_study.store(args.out,"audit.json.gz",audit,args.verify)
    timing=study.read(args.out/"times.json.gz") if args.verify else collect(requests)
    if not args.verify:relative_study.store(args.out,"times.json.gz",timing,False)
    ext=analyze(timing,audit["windows"],False)
    old=HERE.parent/"relative"
    previous=analyze(study.read(old/"times.json.gz"),study.read(old/"audit.json.gz"),True)
    result={"prospective":ext,"retrospective":previous}
    relative_study.store(args.out,"summary.json",result,args.verify)
    print("Validated external tasks",len(audit["windows"]),"; observed query batches",len(requests))
    for f,v in ext.items():
        mix=v["equal_single_all"]
        print(f,{m:round(row["mean"],2) for m,row in mix["times_us"].items()},mix["selection"])


if __name__=="__main__":main()
