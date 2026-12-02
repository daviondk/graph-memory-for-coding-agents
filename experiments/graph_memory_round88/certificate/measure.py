"""Audit scores at every native search and time three exact SQLite plans."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import platform
import sqlite3
import time

import numpy as np
from plans import HERE, R87, engine, Plan, FULL, PARAMS

EXACT=("Full","Last","Next")
MODES=EXACT+("Touch",)
ALL_SCORES=FULL.removesuffix("LIMIT 5\n")
assert ALL_SCORES!=FULL


def encoded(path):
    body=path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)


def audit(sid,session):
    plans={mode:Plan(mode) for mode in MODES}
    vm={m:[0] for m in MODES}
    counts={m:Counter() for m in MODES}
    receipt=[]
    def counter(cell):
        def tick():
            cell[0]+=1
            return 0
        return tick
    try:
        for mode,plan in plans.items():
            plan.db.set_progress_handler(counter(vm[mode]),1)
        for step,cut,row,reads in engine.schedule(session):
            for mode,plan in plans.items():
                vm[mode][0]=0
                plan.ingest(step,row,reads)
                counts[mode]["ingest_vm"]+=vm[mode][0]
            transcript=plans["Full"].db.execute(ALL_SCORES,dict(PARAMS,step=step)).fetchall()
            scores={file:(value,srank) for file,srank,value in transcript}
            ideal=[f for f,sr,score in transcript[:5]]
            # Independent per-file check of *all* bounds, including rows skipped by the live plan.
            for mode in ("Last","Next"):
                entries=plans[mode].db.execute("SELECT file, ceiling FROM bounds").fetchall()
                assert {f for f,ub in entries}==set(scores)
                assert all(scores[f][0]<=ub for f,ub in entries),(sid,step,mode)
            data={}
            for mode,plan in plans.items():
                vm[mode][0]=0
                result,evaluated,inspected=plan.top()
                plan.db.commit()
                executed=vm[mode][0]
                assert plan.top()==(result,0,0)
                if mode=="Full":
                    evaluated=inspected=len(scores)
                if mode in EXACT:
                    assert list(result)==ideal,(sid,step,mode,result,ideal)
                if mode in ("Last","Next"):
                    assert 0<=evaluated<=inspected<=min(evaluated+1,len(scores))
                counts[mode].update(searches=1,evals=evaluated,index_entries=inspected,query_vm=executed,
                                    wrong_order=int(list(result)!=ideal),wrong_set=int(set(result)!=set(ideal)))
                data[mode]=[evaluated,inspected,executed,list(result)]
            receipt.append([step,cut,data])
        for mode,plan in plans.items():
            plan.db.set_progress_handler(None,0)
            counts[mode]["sqlite_bytes"]=len(plan.db.serialize())
    finally:
        for p in plans.values(): p.db.close()
    return counts,receipt


def one_timing(session,mode):
    schedule=list(engine.schedule(session))
    t=time.perf_counter_ns()
    plan=Plan(mode)
    answers=[]
    try:
        for step,cut,row,reads in schedule:
            plan.ingest(step,row,reads)
            ans,_,_=plan.top()
            plan.db.commit()
            answers.append(ans)
    finally:
        plan.db.close()
    elapsed=time.perf_counter_ns()-t
    return elapsed,answers


def sources():
    path=R87/"demo/sessions.json.gz"
    pinned=encoded(R87/"release_sha256.json")
    assert sha256(path.read_bytes()).hexdigest()==pinned[path.relative_to(R87.parents[1]).as_posix()]
    cursor=encoded(R87/"ranking/tasks.json.gz")
    claude=encoded(R87/"cross_agent/tasks.json.gz")
    projects={k:v["project"] for k,v in (cursor|claude).items()}
    sessions=engine.corpus()["sessions"]
    assert set(sessions)<=set(projects)
    return sessions,projects


def evaluate(verify):
    sessions,projects=sources()
    logs={}
    tasks={}
    samples=encoded(HERE/"samples.json.gz") if verify else {}
    for i,(sid,session) in enumerate(sorted(sessions.items())):
        counts,ledger=audit(sid,session)
        logs[sid]=ledger
        tasks[sid]=dict(panel=session["panel"],project=projects[sid],counts=counts)
        ref=[tuple(row[2]["Full"][3]) for row in ledger]
        if not verify:
            times=[]
            for repeat in range(3):
                order=[EXACT[(i+repeat+j)%len(EXACT)] for j in range(len(EXACT))]
                for method in order:
                    ns,answers=one_timing(session,method)
                    assert answers==ref
                    times.append([method,ns])
            samples[sid]=times
        assert [m for m,v in samples[sid]]==[EXACT[(i+r+j)%3] for r in range(3) for j in range(3)]
        assert all(type(v) is int and v>0 for m,v in samples[sid])
    assert samples.keys()==sessions.keys()
    return tasks,logs,samples


def summary(tasks,logs,samples):
    panels={}
    for panel in sorted({s["panel"] for s in tasks.values()}):
        ids=[sid for sid,row in tasks.items() if row["panel"]==panel]
        active=[sid for sid in ids if logs[sid]]
        projects=sorted({tasks[s]["project"] for s in active})
        group=[projects.index(tasks[s]["project"]) for s in active]
        draw=np.random.default_rng(880703).integers(len(projects),size=(10000,len(projects)))
        mass=np.bincount(group)[draw].sum(1)
        totals={m:sum((Counter(tasks[s]["counts"][m]) for s in ids),Counter()) for m in MODES}
        contrasts={}
        def metric(s,m,k):
            if k=="ns":
                return float(np.median([v for method,v in samples[s] if method==m]))
            return tasks[s]["counts"][m].get(k,0)
        for m,n in (("Next","Last"),("Next","Full"),("Last","Full")):
            comps={}
            for k in ("evals","ns","ingest_vm","query_vm"):
                d=np.asarray([(metric(s,m,k)-metric(s,n,k))/len(logs[s]) for s in active])
                z=np.bincount(group,weights=d)[draw].sum(1)/mass
                comps[k]=dict(mean=float(np.mean(d)),ci95=np.quantile(z,[.025,.975]).tolist())
            pos=neg=0
            for s in ids:
                for _,_,values in logs[s]:
                    diff=values[m][0]-values[n][0]
                    pos+=diff>0
                    neg+=diff<0
            comps.update(fewer=neg,more=pos)
            contrasts[f"{m}-{n}"]=comps
        panels[panel]=dict(sessions=len(ids),active=len(active),projects=len(projects),totals=totals,contrasts=contrasts)
    return panels


def store(name,obj,verify):
    file=HERE/name
    data=(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
    if verify:
        assert json.loads(data)==encoded(file),name
    else:
        with file.open("xb") as h:
            h.write(gzip.compress(data,mtime=0) if name.endswith(".gz") else data)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if not __debug__: cli.error("run without -O")
    tasks,logs,samples=evaluate(args.verify)
    for name,obj in (("sessions.json.gz",tasks),("queries.json.gz",logs),("samples.json.gz",samples),
                     ("results.json",summary(tasks,logs,samples))):
        store(name,obj,args.verify)
    print("Verified",len(tasks),"sessions,",sum(map(len,logs.values())),"queries, SQLite",sqlite3.sqlite_version,
          "Python",platform.python_version())
