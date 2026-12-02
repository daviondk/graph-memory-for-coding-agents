"""Warm random-order workloads against the archived Claude retained-search oracle."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
import tempfile
from time import perf_counter_ns
from layouts import HERE,PLANS,create,encode,payloads,respond
from measure import load, write

OLDER=HERE.parent/"event_retraction/claude"
SEED=681701

def workload():
    names=("bank.json.gz","spare.json.gz","oracle.json.gz")
    seal=load(OLDER/"seal.json")
    assert all(sha256((OLDER/n).read_bytes()).hexdigest()==seal[n]["sha256"] for n in names)
    bank,prior,truth=(load(OLDER/n) for n in names)
    projections=load(HERE.parent/"archive/projection-records.json.gz")["Claude-Code-retained"]
    full=[];ops=[];gold=[];states=0
    for tid,trace in enumerate(sorted(bank)):
        previous=None
        for row,sp,y in zip(bank[trace],prior[trace],truth[trace],strict=True):
            step,source,pool,keep,imports=row[:5]
            assert step==sp[0]==y[0]
            hot=row[6];cold=sp[2];events=cold+hot
            state=(source,pool,keep,imports,events,len(cold))
            width=min(2,max(0,min(3,pool)-keep))
            if previous!=state:
                w,cold_len,old,short,min_n,max_n=projections[f"{trace}/{step}"]
                assert min_n==max_n and (width,len(cold),events)==(w,cold_len,old)
                assert [v[1] for v in events]==[v[0] for v in short]
                full.append(dict(id=len(full),trace=tid,start=step,source=source,pool=pool,keep=keep,imports=imports,
                                 cold=len(cold),events=events,width=width,known_minimum=tuple(tuple(s[1]) for s in short)))
            previous=state;states+=1
            assert len(y[2])==1<<len(hot)
            for deleted,pair in enumerate(y[2]):
                for refill,answers in enumerate(pair):
                    prefix,a,b=answers
                    for im,top in enumerate((a,b)):
                        ops.append((tid,step,deleted,refill,im))
                        gold.append((source,tuple(prefix[:width]),tuple(top)))
    assert states==528 and len(full)==len(projections)
    return full,ops,gold,states,len(bank)

def digest_answers(rows):
    return sha256((json.dumps(rows,separators=(",",":"))+"\n").encode()).hexdigest()

def select_quantile(xs,fraction):
    a=sorted(xs);p=(len(a)-1)*fraction;i=int(p)
    return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(p-i)

def query_stats(times):
    all_times=[t for block in times for t in block]
    return dict(p50_us=median(all_times)/1000,p95_us=select_quantile(all_times,.95)/1000,
                median_panel_ms=median(sum(x)/1e6 for x in times),requests_timed=len(all_times))

def run(verify):
    versions,ops,gold,states,trajectories=workload()
    timingfile=HERE/"timings.json.gz"
    frozen=load(timingfile) if verify else {}
    expect=digest_answers(gold)
    info={};clocks={}
    with tempfile.TemporaryDirectory(prefix="r68-clause-sql-",dir=HERE.parents[3]) as tmp:
        directory=Path(tmp)
        for plan in PLANS:
            builds=[];prep=[]
            for rep in range(1 if verify else 3):
                f=directory/(plan+".sqlite")
                f.unlink(missing_ok=True)
                start=perf_counter_ns();data,stats=payloads(plan,versions);middle=perf_counter_ns()
                create(f,plan,data);stop=perf_counter_ns();prep.append((middle-start)/1e6);builds.append((stop-middle)/1e6)
            clocks[plan]=dict(prepare_ms=prep,physical_build_ms=builds,query_ns=[])
            info[plan]=dict(payload=stats,file_bytes=f.stat().st_size)
        dbs={p:sqlite3.connect((directory/(p+".sqlite")).as_uri()+"?mode=ro",uri=True) for p in PLANS}
        try:
            for p,db in dbs.items():
                db.execute("PRAGMA cache_size=-4096");db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
                answers=[respond(db,p,*op) for op in ops]
                assert answers==gold,(p,next((j,ops[j],got,target) for j,(got,target) in enumerate(zip(answers,gold)) if got!=target))
                assert digest_answers(answers)==expect
            orders=[]
            if not verify:
                for block in range(10):
                    order=list(range(len(ops)));random.Random(SEED+block).shuffle(order)
                    plans=list(PLANS[block%5:]+PLANS[:block%5])
                    if block>=5:
                        plans.reverse()
                    orders.append(dict(block=block,plans=plans,query_seed=SEED+block))
                    for p in plans:
                        conn=dbs[p];timings=[];responses=[]
                        for i in order:
                            op=ops[i]
                            start=perf_counter_ns();answer=respond(conn,p,*op);elapsed=perf_counter_ns()-start
                            timings.append(elapsed);responses.append(answer)
                        assert all(a==gold[i] for i,a in zip(order,responses))
                        clocks[p]["query_ns"].append(timings)
            else:
                orders=frozen["orders"];clocks=frozen["clocks"]
        finally:
            for conn in dbs.values():
                conn.close()
    if not verify:
        write(timingfile,dict(orders=orders,clocks=clocks),False)
    for p in PLANS:
        timing=clocks[p]
        assert len(timing["physical_build_ms"])==len(timing["prepare_ms"])==3 and len(timing["query_ns"])==10
        assert all(len(ts)==len(ops) for ts in timing["query_ns"])
        info[p].update(median_prepare_ms=median(timing["prepare_ms"]),median_physical_build_ms=median(timing["physical_build_ms"]),
                       timed=query_stats(timing["query_ns"]))
    result=dict(plans=info,states=states,versions=len(versions),trajectories=trajectories,requests=len(ops),
                ordered_answer_sha256=expect,requests_per_refill_flag=len(ops)//2,sqlite=sqlite3.sqlite_version,
                python=platform.python_version(),platform=platform.platform(),page_bytes=4096,cache_kib=4096,seed=SEED)
    write(HERE/"results.json",result,verify)
    print(result,flush=True)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true")
    run(cli.parse_args().verify)
