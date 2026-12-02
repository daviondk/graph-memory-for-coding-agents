"""Cross the two changes, reproduce every answer, and account for full session time."""
import argparse
from collections import Counter
import gzip
from math import log1p
import json
from pathlib import Path
import platform
import sqlite3
import time

import numpy as np
from optimized import HERE, NAMES, JOINED

from optimized import Optimized, POINT, value, current_and_next
from measure import sources, engine, encoded

PARENT=HERE.parent


def run(method,schedule,reference,timing):
    start=time.perf_counter_ns()
    plan=Optimized(method)
    vm=[0]
    def count():
        vm[0]+=1
        return 0
    if not timing:
        plan.db.set_progress_handler(count,1)
    build=time.perf_counter_ns()-start
    ingest=query=0
    stats=Counter()
    result=[]
    try:
        for i,cut,row,reads in schedule:
            vm[0]=0
            tick=time.perf_counter_ns()
            plan.ingest(i,row,reads)
            mid=time.perf_counter_ns()
            write=vm[0]
            files,evaluations,entries=plan.top()
            plan.db.commit()
            end=time.perf_counter_ns()
            ingest+=mid-tick
            query+=end-mid
            if not timing:
                stats.update(ingest_vm=write,query_vm=vm[0]-write,evaluations=evaluations,
                             entries=entries,searches=1)
            result.append(files)
    finally:
        plan.db.close()
    wall=time.perf_counter_ns()-start
    assert result==reference
    return [wall,build,ingest,query] if timing else dict(stats)


def precision(s):
    plan=Optimized("Combined")
    count=0
    try:
        for i,cut,row,reads in engine.schedule(s):
            plan.ingest(i,row,reads)
            for record in plan.db.execute(JOINED):
                _,f,last,pos,best,width,repeats,opens,sr,rr=record
                assert tuple(record[1:])==plan.db.execute(POINT,(f,)).fetchone()
                parts=(pos,best,width,repeats,opens,sr)
                current,following=current_and_next(parts,i-last,rr)
                assert (current,following)==(value(parts,i-last,rr),value(parts,i-last+1,rr))
                count+=1
    finally:
        plan.db.close()
    return count


def order(i,repeat):
    sign=1 if i%2==0 else -1
    return [NAMES[(i+repeat+sign*j)%len(NAMES)] for j in range(len(NAMES))]


def experiment(verify):
    sessions,projects=sources()
    previous=encoded(PARENT/"queries.json.gz")
    times=encoded(HERE/"samples.json.gz") if verify else {}
    tasks={}
    plan=Optimized("Combined")
    try:
        explain=[r[3] for r in plan.db.execute("EXPLAIN QUERY PLAN "+JOINED)]
    finally:
        plan.db.close()
    assert any("largest" in line for line in explain) and all("TEMP B-TREE" not in line for line in explain)
    for i,(sid,s) in enumerate(sorted(sessions.items())):
        sched=list(engine.schedule(s))
        ref=[tuple(r[2]["Full"][3]) for r in previous[sid]]
        all_features=precision(s)
        stats={m:run(m,sched,ref,False) for m in NAMES}
        assert stats["TwoScans"].get("evaluations",0)==all_features
        for m in ("Cursor","Terms","Combined"):
            assert stats[m].get("evaluations",0)==stats["Point"].get("evaluations",0)
        if not verify:
            t=[]
            for rep in range(6):
                for m in order(i,rep):
                    t.append([m,*run(m,sched,ref,True)])
            times[sid]=t
        assert [x[0] for x in times[sid]]==[m for rep in range(6) for m in order(i,rep)]
        assert all(w>=b+u+q>=0 for m,w,b,u,q in times[sid])
        tasks[sid]=dict(panel=s["panel"],project=projects[sid],searches=len(sched),candidates=all_features,metrics=stats)
    assert set(times)==set(tasks)
    out={"EXPLAIN":explain,"panels":{}}
    for panel in sorted({s["panel"] for s in tasks.values()}):
        ids=[sid for sid,s in tasks.items() if s["panel"]==panel and s["searches"]]
        groups=sorted({tasks[s]["project"] for s in ids})
        idx=[groups.index(tasks[s]["project"]) for s in ids]
        draw=np.random.default_rng(880704).integers(len(groups),size=(10000,len(groups)))
        denom=np.bincount(idx)[draw].sum(1)
        means={}
        vm_totals={}
        per={}
        for m in NAMES:
            per[m]=np.array([np.median([r[1:] for r in times[s] if r[0]==m],axis=0)/tasks[s]["searches"] for s in ids])
            means[m]=per[m].mean(0).tolist()
            vm_totals[m]=sum((Counter(tasks[s]["metrics"][m]) for s in ids),Counter())
        contrasts={}
        for a,b in (("Combined","Full"),("Combined","TwoScans"),("Combined","Point"),("Cursor","Point"),("Terms","Point")):
            d=per[a][:,0]-per[b][:,0]
            bts=np.bincount(idx,weights=d)[draw].sum(1)/denom
            contrasts[a+"-"+b]=dict(ns=float(d.mean()),ci95=np.quantile(bts,[.025,.975]).tolist())
        out["panels"][panel]=dict(active=len(ids),projects=len(groups),ns=means,vm=vm_totals,contrasts=contrasts)
    return tasks,times,out


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if not __debug__: cli.error("run without -O")
    for name,obj in zip(("sessions.json.gz","samples.json.gz","results.json"),experiment(args.verify)):
        p=HERE/name
        body=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
        if args.collect:
            with p.open("xb") as f: f.write(gzip.compress(body,mtime=0) if name.endswith(".gz") else body)
        assert encoded(p)==json.loads(body)
    print("Verified 6 physical plans and all candidate feature computations on",sqlite3.sqlite_version)
