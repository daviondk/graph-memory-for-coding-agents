"""Time the warmed Python-to-SQLite API. A recording never overwrites existing measurements."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack, closing
from functools import lru_cache
import gc
from hashlib import sha256
import importlib.util
import itertools
import json
from pathlib import Path
import platform
import random
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

import psutil

HERE=Path(__file__).resolve().parent
SERVER=HERE.parent
spec=importlib.util.spec_from_file_location("serving_vm",SERVER/"run.py")
service=importlib.util.module_from_spec(spec)
spec.loader.exec_module(service)
ARMS=("json","bind","temp")
REPEATS=16
BLOCKS=12
SEED=640317


def fingerprint(rows):
    return sha256(service.as_json(sorted(rows.items())).encode()).hexdigest()


@lru_cache(maxsize=None)
def bind_sql(na,nc):
    return service.plan("bind-lazy",[""]*na,[""]*nc)[0]


def api(arm,db):
    run=db.execute
    if arm=="json":
        query=service.JSON_QUERY
        encode=service.as_json
        def json_query(a,c):
            if not (a and c):
                return {}
            return dict(run(query,(encode(a),encode(c))).fetchall())
        return json_query
    if arm=="bind":
        def bind_query(a,c):
            if not (a and c):
                return {}
            return dict(run(bind_sql(len(a),len(c)),tuple(a)+tuple(c)).fetchall())
        return bind_query

    queries=[service.temp_write(t,False) for t in service.TABLES]
    def temp_query(a,c):
        if not (a and c):
            return {}
        run("DELETE FROM anchors")
        run("DELETE FROM candidates")
        for path in a:
            run(queries[0],(path,))
        for path in c:
            run(queries[1],(path,))
        active=run(service.READ_ANCHORS).fetchall()
        pool=dict(run(service.READ_POOL).fetchall())
        if not active or not pool:
            return {}
        return {pool[k]:n for k,n in run(service.old.CANDIDATE).fetchall()}
    return temp_query


def inputs():
    cases=defaultdict(lambda:defaultdict(list))
    for pool in service.SOURCES:
        for q,row in service.read(service.DISPATCH/(pool+"-inputs.json.gz")).items():
            a=row["anchors"]
            c=[p for p in row["paths"] if p not in a]
            reference=service.counts(row["paths"],row["events"])
            cases[row["base"]][pool,bool(a and c)].append((q,a,c,reference))
    return cases


def usage():
    return psutil.cpu_percent(percpu=True,interval=1)


def environment():
    clock=time.get_clock_info("perf_counter")
    name=subprocess.check_output(["powershell","-NoProfile","-Command",
                                   "(Get-CimInstance Win32_Processor).Name"],text=True).strip()
    return dict(cpu=name,physical_cores=psutil.cpu_count(logical=False),logical_cores=psutil.cpu_count(),
                python=sys.version,os=platform.system()+" "+platform.release()+" "+platform.version(),
                sqlite=sqlite3.sqlite_version,psutil=psutil.__version__,platform=platform.machine(),
                timer=dict(implementation=clock.implementation,resolution=clock.resolution,monotonic=clock.monotonic,
                           adjustable=clock.adjustable),default_priority=str(psutil.Process().nice()))


def measure_group(queries, functions, rng):
    expected=[e for _,a,c,e in queries]
    request=[(a,c) for _,a,c,_ in queries]
    for _ in range(2):
        for arm in ARMS:
            assert [functions[arm](a,c) for a,c in request]==expected
    orders=list(itertools.permutations(ARMS))*2
    rng.shuffle(orders)
    records=[]
    for order in orders:
        ns={}
        for arm in order:
            function=functions[arm]
            before=time.perf_counter_ns()
            answer=[[function(a,c) for a,c in request] for _ in range(REPEATS)]
            after=time.perf_counter_ns()
            ns[arm]=after-before
            assert ns[arm]>0 and len(answer)==REPEATS and all(one==expected for one in answer)
            del answer
        records.append(dict(order=list(order),ns=ns))
    return dict(queries=[(q,fingerprint(e)) for q,a,c,e in queries],blocks=records)


def record(out):
    target=out/"measurements.json.gz"
    if target.exists():
        raise FileExistsError("Choose a fresh output directory for another physical run.")
    cases=inputs()
    histories=service.past.archived_history()
    histories.update(service.read(service.R63/"dense_transfer"/"extra-history.json.gz"))
    stamps=[service.DISPATCH/(t+"-inputs.json.gz") for t in service.SOURCES]
    stamps.extend([SERVER/"run.py",HERE/"timing.py",HERE/"PROTOCOL_RU.md"])
    env=environment()
    p=psutil.Process()
    allowed=p.cpu_affinity()
    baseline=[usage(),usage()]
    choices=[i for i in allowed if i!=0] or allowed
    core=min(choices,key=lambda i:(baseline[0][i]+baseline[1][i],i))
    env.update(initial_affinity=allowed,chosen_logical_cpu=core,initial_cpu_percent=baseline,
               eligible_load_mean=round(statistics.mean((baseline[0][i]+baseline[1][i])/2 for i in allowed),2))
    rng=random.Random(SEED)
    revs=sorted(cases)
    rng.shuffle(revs)
    records=[]
    gc_initial=gc.isenabled()
    p.cpu_affinity([core])
    try:
        assert p.cpu_affinity()==[core]
        gc.disable()
        start=time.perf_counter_ns()
        with tempfile.TemporaryDirectory(prefix=".index-",dir=out) as name:
            file=Path(name)/"rev.sqlite"
            for base in revs:
                by_group=cases[base]
                source=histories.get(base,{}).get("history",[])
                assert source or all(not a for rows in by_group.values() for _,a,_,_ in rows)
                service.old.construct(file,source)
                with ExitStack() as stack:
                    functions={}
                    shapes={(len(a),len(c)) for rows in by_group.values() for _,a,c,_ in rows if a and c}
                    for arm in ARMS:
                        db=stack.enter_context(closing(sqlite3.connect(file,cached_statements=512)))
                        service.prepare(db,arm+"-lazy",shapes)
                        db.set_progress_handler(None,0)
                        functions[arm]=api(arm,db)
                    order=sorted(by_group)
                    rng.shuffle(order)
                    for pool,active in order:
                        rows=by_group[pool,active]
                        receipt=measure_group(rows,functions,rng)
                        records.append(dict(base=base,pool=pool,active=active,**receipt))
                file.unlink()
        env["experiment_seconds_including_rebuild"]=(time.perf_counter_ns()-start)/1e9
    finally:
        if gc_initial:
            gc.enable()
        p.cpu_affinity(allowed)
    env["final_cpu_percent"]=usage()
    stamp={f.relative_to(HERE.parents[2]).as_posix():sha256(f.read_bytes().replace(b"\r\n",b"\n")
           if f.suffix not in (".gz",".sqlite") else f.read_bytes()).hexdigest() for f in stamps}
    service.write(target,dict(environment=env,seed=SEED,inner_repeats=REPEATS,blocks=BLOCKS,
                            sources=stamp,groups=records))
    return target


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True,help="Fresh directory for a new physical timing file.")
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    file=record(args.out)
    print(file, file.stat().st_size)


if __name__=="__main__":
    main()
