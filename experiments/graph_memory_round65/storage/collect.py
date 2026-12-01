"""Collect paired timing receipts for four exact physical schemas and five serving modes."""
import argparse
from collections import Counter
from contextlib import ExitStack, closing
import gc
from hashlib import sha256
import itertools
from pathlib import Path
import random
import shutil
import sqlite3
import tempfile
import time
import psutil

import stores as s
import workloads as wl

HERE=s.HERE
SEED=650317
INNER=16
BLOCKS=10


def balance(rng):
    order=list(s.ARMS)
    rng.shuffle(order)
    rev=order[::-1]
    shifts=[seq[k:]+seq[:k] for seq in (order,rev) for k in range(len(seq))]
    rng.shuffle(shifts)
    assert all(len(set(o[i] for o in shifts))==5 for i in range(5))
    return shifts


def measure(rows,dbs,rng):
    funcs={m:s.implementation(m,db) for m,db in dbs.items()}
    params=[(a,c) for q,a,c,e in rows]
    expected=[e for q,a,c,e in rows]
    counters={}
    for m,db in dbs.items():
        meter=s.Counted(db)
        probe=s.implementation(m,meter)
        assert [probe(a,c) for a,c in params]==expected
        counters[m]=dict(sql_calls=meter.calls,sql_rows=meter.rows,blob_bytes=meter.blob_bytes)
    for _ in range(2):
        for fn in funcs.values():
            assert [fn(a,c) for a,c in params]==expected
    blocks=[]
    assert all(db.in_transaction for db in dbs.values())
    for order in balance(rng):
        ns={}
        for arm in order:
            fn=funcs[arm]
            start=time.perf_counter_ns()
            issued=[[fn(a,c) for a,c in params] for _ in range(INNER)]
            elapsed=time.perf_counter_ns()-start
            assert elapsed>0 and len(issued)==INNER and all(x==expected for x in issued)
            ns[arm]=elapsed
            del issued
        blocks.append(dict(order=order,ns=ns))
    assert all(db.in_transaction for db in dbs.values())
    return dict(queries=[[q,s.prior.fingerprint(e)] for q,a,c,e in rows],counters=counters,blocks=blocks)


def complete(scratch,tag,batches,histories,rng):
    records=[]
    sources={}
    bases=sorted(batches)
    rng.shuffle(bases)
    for base in bases:
        build_start=time.perf_counter_ns()
        adj=s.graph(histories[base])
        shared_ns=time.perf_counter_ns()-build_start
        order=list(s.SCHEMAS)
        rng.shuffle(order)
        types={}
        with tempfile.TemporaryDirectory(dir=scratch,prefix="rev-") as name:
            folder=Path(name)
            for schema in order:
                used=sum(p.stat().st_size for p in folder.iterdir())
                free=shutil.disk_usage(scratch).free
                available=min(150*1024**2-used,free-148*1024**2)
                if available < 4096:
                    raise RuntimeError("Insufficient D: scratch capacity for this snapshot")
                types[schema]=s.build(folder/(schema+".sqlite"),schema,adj,available//4096)
                assert shutil.disk_usage(scratch).free>=140*1024**2
            bytes_at_rest=sum(p.stat().st_size for p in folder.iterdir())
            assert bytes_at_rest<=150*1024**2
            with ExitStack() as stack:
                dbs={}
                for arm in s.ARMS:
                    path=folder/(("paths" if arm=="stream" else arm)+".sqlite")
                    db=stack.enter_context(closing(sqlite3.connect(path,cached_statements=512)))
                    db.execute("BEGIN")
                    db.set_progress_handler(None,0)
                    assert db.in_transaction
                    dbs[arm]=db
                groups=sorted(batches[base])
                rng.shuffle(groups)
                for pool,active in groups:
                    trial=measure(batches[base][pool,active],dbs,rng)
                    records.append(dict(base=base,pool=pool,active=active,**trial))
        weight=sum(sum(p.values()) for p in adj.values())
        sources[base]=dict(graph_build_ns=shared_ns,build_order=order,schemas=types,
                           anchors=len(adj),pairs=sum(map(len,adj.values())),weights=weight,
                           split_bytes=bytes_at_rest)
    return dict(name=tag,bases=sources,groups=records)


def unit(scope):
    adj=s.graph([("two",2,["a","b"]),("one",3,["a","b","ю'?.py"])])
    tests=[([],["b"],{}),(["a"],[],{}),(["unknown"],["b"],{}),
           (["a","a"],["b","b","ю'?.py"],{"b":2,"ю'?.py":1}),
           (["a","ю'?.py"],["b"],{"b":3})]
    for schema in s.SCHEMAS:
        s.build(scope/(schema+".sqlite"),schema,adj)
    for arm in s.ARMS:
        path=scope/(("paths" if arm=="stream" else arm)+".sqlite")
        with closing(sqlite3.connect(path,cached_statements=512)) as db:
            db.execute("BEGIN")
            fn=s.implementation(arm,db)
            for a,c,e in tests:
                assert fn(a,c)==e
    return len(tests)*len(s.ARMS)


def snapshot(out):
    target=out/"measurements.json.gz"
    if target.exists():
        raise FileExistsError("Choose a fresh output directory to preserve the physical recording.")
    real,hist=wl.real()
    stress,generated=wl.stress()
    env=s.prior.environment()
    process=psutil.Process()
    allowed=process.cpu_affinity()
    usage=[s.prior.usage(),s.prior.usage()]
    opts=[i for i in allowed if i!=0] or allowed
    core=min(opts,key=lambda i:(usage[0][i]+usage[1][i],i))
    env.update(initial_affinity=allowed,chosen_logical_cpu=core,initial_cpu_percent=usage)
    initial_gc=gc.isenabled()
    process.cpu_affinity([core])
    try:
        assert process.cpu_affinity()==[core]
        gc.disable()
        start=time.perf_counter_ns()
        with tempfile.TemporaryDirectory(prefix=".work-",dir=out) as name:
            root=Path(name)
            unit_count=unit(root)
            # Stress and public workloads have separate random streams and no parameter selection.
            sensitivity=complete(root,"stress",stress,generated,random.Random(SEED+1))
            public=complete(root,"public",real,hist,random.Random(SEED))
        env["experiment_seconds_including_rebuild"]=(time.perf_counter_ns()-start)/1e9
    finally:
        if initial_gc:
            gc.enable()
        process.cpu_affinity(allowed)
    env["final_cpu_percent"]=s.prior.usage()
    inputs=[HERE/n for n in ("PROTOCOL_RU.md","SCRATCH_LIMIT.md","collect.py","stores.py","workloads.py")]
    inputs.extend(s.prior.service.DISPATCH/(p+"-inputs.json.gz") for p in s.prior.service.SOURCES)
    inputs.extend([s.prior.service.past.R55/"history.json.gz",s.prior.service.past.R56/"histories.json.gz",
                   s.prior.service.R63/"dense_transfer"/"extra-history.json.gz",s.prior.HERE/"timing.py",
                   s.prior.SERVER/"run.py"])
    checks={}
    for f in inputs:
        b=f.read_bytes()
        checks[f.relative_to(HERE.parents[1]).as_posix()]=sha256(b if f.suffix==".gz" else b.replace(b"\r\n",b"\n")).hexdigest()
    s.prior.service.write(target,dict(seed=SEED,inner=INNER,blocks=BLOCKS,environment=env,sources=checks,
                                      unit_checks=unit_count,public=public,stress=sensitivity))
    print(target,target.stat().st_size)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,required=True)
    arg=cli.parse_args()
    arg.out.mkdir(exist_ok=True,parents=True)
    snapshot(arg.out)
