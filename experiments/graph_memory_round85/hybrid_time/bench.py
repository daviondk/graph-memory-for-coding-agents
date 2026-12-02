"""Balanced local client and SQLite session measurements."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
from itertools import permutations
import json
import os
from pathlib import Path
import platform
import sqlite3
import statistics
import subprocess
import sys
import time

import numpy as np
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"hybrid"))
import replay_hybrid as prior
from layout import Hybrid,InternPool
from row_storage import CompleteRows
from routes import Client
from server import Server

ARMS=("HybridLRU","InternPool","PlusBoth")
SEED=850916
RUNS=6
def require(cond,msg):
    if not cond:
        raise ValueError(msg)
def key(s):
    return sha256((str(SEED)+"|"+s).encode()).hexdigest()
def save(name,obj,verify=False):
    p=HERE/name
    if verify:
        require(obj==load(name),name)
        return
    b=(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(",",":"))+"\n").encode()
    with p.open("xb") as f:
        f.write(gzip.compress(b,mtime=0) if name.endswith(".gz") else b)
def load(name):
    p=HERE/name
    b=p.read_bytes()
    return json.loads(gzip.decompress(b) if name.endswith(".gz") else b)
def bank():
    return {p+"/"+sid:(p,task,project,[(tuple(w),tuple(q for _,q in qs)) for w,qs in records])
            for p,sid,task,project,new,records in prior.spring_new() if new}
def make(name):
    if name=="HybridLRU":
        return Hybrid("LRU"),"PlusByte"
    if name=="PlusBoth":
        return CompleteRows("PlusByte",128),"PlusByte"
    return InternPool(128),"Fused"

def complete(name,records):
    plan,mode=make(name)
    writer=Client(mode)
    db=Server(mode)
    try:
        for i,(w,qs) in enumerate(records):
            db.write(i,w,writer.write(w,replies=True))
            plan.write(w)
            for q in qs:
                plan.read(q,db)
    finally:
        db.db.close()

def reading(name,records):
    plan,mode=make(name)
    writer=Client(mode)
    db=Server(mode)
    elapsed=[]
    now=time.perf_counter_ns
    try:
        for i,(w,qs) in enumerate(records):
            db.write(i,w,writer.write(w,replies=True))
            plan.write(w)
            for q in qs:
                start=now()
                plan.read(q,db)
                end=now()
                elapsed.append(end-start)
    finally:
        db.db.close()
    return elapsed

def audit(rows):
    frozen=prior.transfer_io.read(prior.HERE/"task_metrics.json.gz")
    report={}
    for sid,(_,_,_,records) in rows.items():
        local={}
        for name in ARMS:
            plan,mode=make(name)
            writer=Client(mode)
            db=Server(mode)
            original=[]
            reads=0
            outputs=0
            try:
                for i,(w,qs) in enumerate(records):
                    original.append(w)
                    db.write(i,w,writer.write(w,replies=True))
                    plan.write(w)
                    for q in qs:
                        expected=[(k,v) for k,v in enumerate(original) if q in v]
                        actual=plan.read(q,db)
                        require(actual==expected,(sid,name,"mismatched answer",i))
                        reads+=1
                        outputs+=len(actual)
                ref=frozen[sid]["methods"][name]
                m={k:plan.metrics[k] for k in ("sql","rows","blob","reads","peak_client")}
                require(all(v==ref.get(k,0) for k,v in m.items()),(sid,name,m,ref))
                require(reads==m["reads"] and db.finish().get("selects",0)==m["sql"],(sid,name,"SELECT mismatch"))
                local[name]=m
            finally:
                db.db.close()
        report[sid]=dict(reads=reads,answers=outputs,methods=local)
    return report

def scheduling(rows,part):
    order=list(permutations(ARMS))
    schedules={s:sorted(order,key=lambda p:key(part+"|"+s+"|"+"+".join(p))) for s in rows}
    return [(s,r,schedules[s][r]) for r in range(RUNS)
            for s in sorted(rows,key=lambda s:key(part+"|"+str(r)+"|"+s))]
def inputs_hashes():
    mods=[prior,sys.modules["row_storage"],sys.modules["layout"],sys.modules["compare"],sys.modules["routes"],
          sys.modules["server"],sys.modules["cache"],sys.modules["wide"],sys.modules["plans"],sys.modules["tagcodec"]]
    paths={Path(m.__file__).resolve() for m in mods}
    paths.update(prior.HERE/f for f in ("inputs.json.gz","catalog.json.gz","task_metrics.json.gz"))
    paths.update([HERE/"PROTOCOL_RU.md",Path(__file__)])
    return {p.relative_to(HERE.parents[1]).as_posix():sha256(p.read_bytes()).hexdigest() for p in paths}

def hw():
    clock=time.get_clock_info("perf_counter")
    return dict(python=sys.version,executable=sys.executable,platform=platform.platform(),cpu=platform.processor(),
                cores=os.cpu_count(),sqlite=sqlite3.sqlite_version,numpy=np.__version__,opt=sys.flags.optimize,
                pythonhashseed=os.environ["PYTHONHASHSEED"],counter=vars(clock))
def measure():
    require(sys.flags.optimize==1 and os.environ.get("PYTHONHASHSEED")==str(SEED),"use --measure in unoptimized parent")
    require(not (HERE/"times.json.gz").exists(),"measurements already sealed")
    rows=bank()
    checks=audit(rows)
    print("Preverified",len(rows),"sessions and",sum(v["reads"] for v in checks.values()),"reads per arm under -O",flush=True)
    metadata=hw()
    raw={s:{name:{"session":[],"read":[]} for name in ARMS} for s in rows}
    now=time.perf_counter_ns
    for part in ("session","read"):
        sample=next(v[3] for sid,v in sorted(rows.items()) if checks[sid]["reads"])
        for name in ARMS:
            (complete if part=="session" else reading)(name,sample)
        for sid,rep,ordered in scheduling(rows,part):
            records=rows[sid][3]
            for name in ordered:
                if part=="session":
                    start=now()
                    complete(name,records)
                    outcome=now()-start
                else:
                    outcome=reading(name,records)
                raw[sid][name][part].append(outcome)
        print(part,"complete",flush=True)
    overhead=[]
    for _ in range(10000):
        first=now()
        last=now()
        overhead.append(last-first)
    metadata.update(clock_empty_p50_ns=statistics.median(overhead),clock_empty_p95_ns=float(np.quantile(overhead,.95)),hashes=inputs_hashes())
    save("times.json.gz",raw)
    save("audit.json.gz",checks)
    save("machine.json",metadata)
    save("results.json",summarize(rows,raw))
    print("Completed all three implementations in six balanced orders.",flush=True)

def summarize(rows,raw):
    result={}
    for panel in ("Spring2","Spring3"):
        subset=sorted(s for s,r in rows.items() if r[0]==panel)
        counts={s:sum(len(q) for _,q in rows[s][3]) for s in subset}
        active=[s for s in subset if counts[s]]
        projects=sorted({rows[s][2] for s in active})
        group=[projects.index(rows[s][2]) for s in active]
        draws=np.random.default_rng(SEED).integers(len(projects),size=(10000,len(projects)))
        summary=dict(sessions=len(subset),active=len(active),projects=len(projects),writes=sum(len(rows[s][3]) for s in subset),
                     reads=sum(counts.values()),modes={})
        for part in ("session","read"):
            means={}
            methods={}
            for name in ARMS:
                norms={}
                evt=[]
                for s in subset:
                    obs=raw[s][name][part]
                    require(len(obs)==6,(panel,part,s))
                    if part=="read":
                        require(all(len(sweep)==counts[s] and all(x>0 for x in sweep) for sweep in obs),(panel,s,"read count"))
                        evt.extend(statistics.median(e)/1000 for e in zip(*obs))
                        obs=[sum(xs) for xs in obs]
                    else:
                        require(all(x>0 for x in obs),(panel,s,"nonpositive time"))
                    norms[s]=statistics.median(obs)/1000
                means[name]=np.array([norms[s]/counts[s] for s in active])
                z=dict(mean_us=float(means[name].mean()),p95_session_us=float(np.quantile(means[name],.95)),
                       overall_us=sum(norms.values())/sum(counts.values()))
                if evt:
                    z.update(event_p50_us=float(np.quantile(evt,.5)),event_p95_us=float(np.quantile(evt,.95)))
                methods[name]=z
            contrasts={}
            for control in ARMS[1:]:
                diff=means[ARMS[0]]-means[control]
                den=np.bincount(group)[draws].sum(axis=1)
                boot=np.bincount(group,weights=diff)[draws].sum(axis=1)/den
                contrasts[control]=dict(delta_us=float(diff.mean()),ci95=np.quantile(boot,[.025,.975]).tolist(),
                   wins=int((diff<0).sum()),ties=int((diff==0).sum()),losses=int((diff>0).sum()))
            summary["modes"][part]=dict(methods=methods,hybrid_minus=contrasts)
        result[panel]=summary
    return result

def check():
    require(sys.flags.optimize==1,"verify preflight in benchmark configuration")
    rows=bank()
    raw=load("times.json.gz")
    machine=load("machine.json")
    require(machine["hashes"]==inputs_hashes(),"implementation or input digest changed")
    require(set(raw)==set(rows) and all(set(v)==set(ARMS) for v in raw.values()),"ledger mismatch")
    save("audit.json.gz",audit(rows),True)
    save("results.json",summarize(rows,raw),True)
    for panel,z in load("results.json").items():
        print(panel,z["active"],z["reads"],z["modes"]["session"]["hybrid_minus"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    opt=cli.add_mutually_exclusive_group(required=True)
    for flag in ("measure","verify","worker-measure","worker-verify"):
        opt.add_argument("--"+flag,action="store_true")
    args=cli.parse_args()
    if args.worker_measure:
        measure()
    elif args.worker_verify:
        check()
    else:
        env=dict(os.environ,PYTHONHASHSEED=str(SEED))
        flag="--worker-measure" if args.measure else "--worker-verify"
        subprocess.run([sys.executable,"-B","-O",str(Path(__file__)),flag],env=env,check=True)

