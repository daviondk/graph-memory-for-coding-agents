"""Run a registered transfer of the four physical serving modes on the sealed BugsJS inputs."""
import argparse
from collections import Counter
from contextlib import ExitStack, closing
from functools import lru_cache
import gc
from hashlib import sha256
import itertools
from pathlib import Path
import random
import shutil
import sqlite3
import sys
import tempfile
import time
import psutil

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import stores as s

EXTERNAL=s.HERE.parents[1]/"graph_memory_round64/external"
MODES=("id","paths","stream","mixed")
STORAGE=("id","paths","fan")
HOW=("explicit","with_inferred")
SOURCE="e6edff6390291485357014120b8bcb7ff130b798daf87af45dd120bce55a803b"
ACTOR="048fb391d309351bfe593eb1f9b8b4c6787d7b0a7f5e0bed3dda748d7cb97544"
OMIT={"Pencilblue/4","Pencilblue/5"}
SEED=650318


def pinned(name,digest):
    f=EXTERNAL/name
    assert sha256(f.read_bytes()).hexdigest()==digest
    return s.prior.service.read(f)


def roster():
    snap=pinned("article-source.json.gz",SOURCE)["rows"]
    actors=pinned("article-actor-inputs.json.gz",ACTOR)
    assert set(snap)==set(actors) and len(actors)==89
    rows={}
    for q in sorted(set(snap)-OMIT):
        source=snap[q]
        root=source["base"]
        assert root not in rows
        actor=actors[q]
        pool=[n for n,score in actor["pool"]]
        assert len(pool)==20 and len(set(pool))==20
        inputs={}
        for h in HOW:
            previous=actor["stored"][h]
            a=previous["anchors"]
            c=[p for p in pool if p not in a]
            observed=Counter(pool[i] for events in previous["events"] for _,_,ids in events for i in ids)
            inputs[h]=(a,c,dict(observed))
        rows[root]=dict(q=q,project=q.split("/")[0],history=source["past"],inputs=inputs)
    assert sum(r["project"]!="Eslint" for r in rows.values())==69 and len(rows)==87
    assert sum(r["project"]!="Eslint" and bool(r["inputs"]["explicit"][0]) for r in rows.values())==23
    return rows


@lru_cache(maxsize=None)
def fan_sql(n):
    return "SELECT COALESCE(sum(degree),0) FROM fan WHERE anchor IN ("+s.qmarks(n)+")"


def mixed_api(id_db,path_db,metadata,observed=None):
    use_id=s.implementation("id",id_db)
    use_stream=s.implementation("stream",path_db)
    def answer(a,c):
        if not (a and c):
            if observed is not None: observed.append("empty")
            return {}
        if any(len(p.encode())>=480 for p in itertools.chain(a,c)):
            if observed is not None: observed.append("long_id")
            return use_id(a,c)
        degree=metadata.execute(fan_sql(len(a)),a).fetchall()[0][0]
        if degree==0:
            if observed is not None: observed.append("absent")
            return {}
        if degree>20:
            if observed is not None: observed.append("degree_id")
            return use_id(a,c)
        if observed is not None: observed.append("stream")
        return use_stream(a,c)
    return answer


def api(mode,connections,observed=None):
    if mode=="mixed":
        return mixed_api(*connections,observed=observed)
    return s.implementation(mode,connections[0])


def make(folder,k,adj):
    path=folder/(k+".sqlite")
    free=shutil.disk_usage(folder).free
    if free < 145*1024**2:
        raise RuntimeError("Insufficient D: space.")
    budget=min(145*1024**2-sum(p.stat().st_size for p in folder.iterdir()),free-140*1024**2)//4096
    assert budget>0
    if k!="fan":
        return s.build(path,k,adj,budget)
    start=time.perf_counter_ns()
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA page_size=4096")
        db.execute("PRAGMA max_page_count="+str(budget))
        db.execute("CREATE TABLE fan(anchor TEXT PRIMARY KEY,degree INTEGER NOT NULL) WITHOUT ROWID")
        db.executemany("INSERT INTO fan VALUES(?,?)",((a,len(ns)) for a,ns in adj.items()))
        db.execute("ANALYZE")
        db.commit()
    elapsed=time.perf_counter_ns()-start
    return dict(build_ns=elapsed,bytes=path.stat().st_size,degree_rows=len(adj))


def schedule(rng):
    seq=list(MODES)
    rng.shuffle(seq)
    orders=[v[i:]+v[:i] for v in (seq,seq[::-1]) for i in range(len(seq))]
    rng.shuffle(orders)
    return orders


def one(params,connections,rng):
    a,c,ref=params
    funcs={m:api(m,dbs) for m,dbs in connections.items()}
    counters={}
    labels=[]
    for mode,dbs in connections.items():
        meters=[s.Counted(db) for db in dbs]
        fn=api(mode,meters,labels)
        assert fn(a,c)==ref
        counters[mode]=dict(calls=sum(o.calls for o in meters),rows=sum(o.rows for o in meters))
    assert len(labels)==1
    for _ in range(2):
        for f in funcs.values():
            assert f(a,c)==ref
    blocks=[]
    assert all(v.in_transaction for vv in connections.values() for v in vv)
    for order in schedule(rng):
        ns={}
        for m in order:
            fn=funcs[m]
            start=time.perf_counter_ns()
            values=[fn(a,c) for i in range(32)]
            ns[m]=time.perf_counter_ns()-start
            assert ns[m]>0 and len(values)==32 and all(x==ref for x in values)
            del values
        blocks.append(dict(order=order,ns=ns))
    assert all(v.in_transaction for vv in connections.values() for v in vv)
    return dict(anchor_count=len(a),eligible=len(c),positive=len(ref),weight=sum(ref.values()),
                hash=s.prior.fingerprint(ref),route=labels[0],counter=counters,blocks=blocks)


def collect(out):
    target=out/"measurements.json.gz"
    if target.exists():
        raise FileExistsError("Use a fresh output directory to collect another physical measurement.")
    source=roster()
    env=s.prior.environment()
    cpu=psutil.Process()
    allowed=cpu.cpu_affinity()
    usage=[s.prior.usage(),s.prior.usage()]
    opts=[i for i in allowed if i!=0] or allowed
    core=min(opts,key=lambda i:(usage[0][i]+usage[1][i],i))
    env.update(initial_affinity=allowed,chosen_logical_cpu=core,initial_cpu_percent=usage)
    initial_gc=gc.isenabled()
    cpu.cpu_affinity([core])
    rng=random.Random(SEED)
    revs=sorted(source)
    rng.shuffle(revs)
    records=[]
    try:
        assert cpu.cpu_affinity()==[core]
        gc.disable()
        start=time.perf_counter_ns()
        for rev in revs:
            entry=source[rev]
            graph_start=time.perf_counter_ns()
            adj=s.graph(entry["history"])
            graph_ns=time.perf_counter_ns()-graph_start
            order=list(STORAGE)
            rng.shuffle(order)
            schemas={}
            with tempfile.TemporaryDirectory(dir=out,prefix="rev-") as name:
                folder=Path(name)
                for k in order:
                    schemas[k]=make(folder,k,adj)
                with ExitStack() as stack:
                    conns={}
                    for m,required in (("id",("id",)),("paths",("paths",)),("stream",("paths",)),("mixed",STORAGE)):
                        conns[m]=[]
                        for k in required:
                            db=stack.enter_context(closing(sqlite3.connect(folder/(k+".sqlite"),cached_statements=512)))
                            db.execute("BEGIN")
                            db.set_progress_handler(None,0)
                            conns[m].append(db)
                    methods=list(HOW)
                    rng.shuffle(methods)
                    trials=[]
                    for h in methods:
                        data=one(entry["inputs"][h],conns,rng)
                        trials.append(dict(how=h,**data))
            records.append(dict(base=rev,id=entry["q"],project=entry["project"],common_graph_build_ns=graph_ns,
                                schemas=schemas,build_order=order,queries=trials))
        env["experiment_seconds_including_rebuild"]=(time.perf_counter_ns()-start)/1e9
    finally:
        if initial_gc:
            gc.enable()
        cpu.cpu_affinity(allowed)
    env["final_cpu_percent"]=s.prior.usage()
    sources={}
    for path in (EXTERNAL/"article-source.json.gz",EXTERNAL/"article-actor-inputs.json.gz",HERE/"PROTOCOL_RU.md",
                 HERE/"experiment.py",s.HERE/"stores.py",s.prior.HERE/"timing.py",s.prior.SERVER/"run.py"):
        b=path.read_bytes()
        sources[path.relative_to(s.HERE.parents[1]).as_posix()]=sha256(b if path.suffix==".gz" else b.replace(b"\r\n",b"\n")).hexdigest()
    s.prior.service.write(target,dict(seed=SEED,inner=32,blocks=8,environment=env,sources=sources,records=records))
    print(target,target.stat().st_size)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,required=True)
    arg=cli.parse_args()
    arg.out.mkdir(exist_ok=True,parents=True)
    collect(arg.out)
