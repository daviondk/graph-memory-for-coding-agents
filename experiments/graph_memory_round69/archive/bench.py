"""Build five SQLite archives for historical graph memory and compare identical historical requests."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import random
import sqlite3
from statistics import median
import tempfile
from time import perf_counter_ns

from plans import HERE,H,K,LAYOUTS,build,prepare,query
from bank import read,save
from reach import postings


def data():
    source=HERE.parent/"reachability"
    for label in ("swe","mimo","new-mimo"):
        rows=read(source/(label+".json.gz"))
        yield label,[[(d,tuple(ps)) for _,d,ps in es] for _,es in sorted(rows.items()) if es]
    rng=random.Random(69029)
    yield "topics",[[(12,tuple(rng.sample(range(20*((t//8)%2),20*((t//8)%2)+30),12))) for t in range(256)]]


def workload(streams):
    rng=random.Random(69036)
    requests=[]
    for sid,seq in enumerate(streams):
        seen=set()
        for r,(_,ps) in enumerate(seq):
            seen.update(ps)
            for l in range(max(0,r-H+1),r+1):
                expected=tuple(sorted(postings(seq[l:r+1],K)))
                requests.append(((sid,l,r,None),expected))
                probes=set()
                if ps:
                    probes.add(ps[(r+l)%len(ps)])
                probes.add(rng.choice(sorted(seen)) if seen and rng.random()<0.75 else 0)
                for p in sorted(probes):
                    requests.append(((sid,l,r,p),p in expected))
    rng.shuffle(requests)
    return requests


def take(db,mode,requests,capture):
    samples={"lookup":[],"all":[]}
    for q,gold in requests:
        start=perf_counter_ns()
        value=query(db,mode,q)
        elapsed=perf_counter_ns()-start
        assert value==gold,(mode,q,value,gold)
        if capture:
            samples["all" if q[3] is None else "lookup"].append(elapsed)
    return samples


def measure(label,streams,folder,verify,stored,handles,pinned_reader=False):
    requests=workload(streams)
    digest=sha256(json.dumps(requests,separators=(",",":")).encode()).hexdigest()
    stats={}
    conns={}
    timings={} if not verify else stored
    for mode in LAYOUTS:
        preparations=[]
        commits=[]
        for i in range(1 if verify else 3):
            dst=folder/f"{mode}-{i}.db"
            a=perf_counter_ns()
            states,records=prepare(streams,mode)
            b=perf_counter_ns()
            build(dst,mode,states,records)
            end=perf_counter_ns()
            preparations.append(b-a)
            commits.append(end-b)
        conns[mode]=sqlite3.connect(dst)
        handles.callback(conns[mode].close)
        conns[mode].execute("PRAGMA cache_size=-4096")
        conns[mode].execute("PRAGMA query_only=ON")
        assert conns[mode].execute("PRAGMA integrity_check").fetchone()==("ok",)
        if pinned_reader:
            conns[mode].execute("BEGIN")
            conns[mode].execute("SELECT COUNT(*) FROM state").fetchone()
        take(conns[mode],mode,requests,False)
        if not verify:
            timings[mode]={"prepare_ns":preparations,"write_ns":commits,"all":[],"lookup":[]}
        stats[mode]=dict(file_bytes=dst.stat().st_size,states=len(states),rows=len(records),
                         blob_bytes=sum(len(row[-1]) for row in records) if mode!="promotion_rows" else None)
    if not verify:
        for iteration in range(5):
            for mode in LAYOUTS[iteration:]+LAYOUTS[:iteration]:
                got=take(conns[mode],mode,requests,True)
                for kind,v in got.items():
                    timings[mode][kind].extend(v)
    for mode,db in conns.items():
        db.close()
        stat=stats[mode]
        tm=timings[mode]
        stat["prep_ms"]=round(median(tm["prepare_ns"])/1e6,3)
        stat["insert_commit_ms"]=round(median(tm["write_ns"])/1e6,3)
        for tag in ("lookup","all"):
            v=sorted(tm[tag])
            expect=sum((q[3] is None)==(tag=="all") for q,_ in requests)
            assert len(v)==5*expect
            stat[tag]=dict(n=expect,p50_us=round(median(v)/1000,2),p95_us=round(v[(95*len(v)-1)//100]/1000,2))
    print(label,{m:(v["file_bytes"],v["all"]["p95_us"],v["lookup"]["p95_us"]) for m,v in stats.items()},flush=True)
    return dict(requests=len(requests),request_answer_sha256=digest,plans=stats),timings


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--pinned-reader",action="store_true")
    args=cli.parse_args()
    prefix="pinned-" if args.pinned_reader else ""
    facts={}
    times=read(HERE/(prefix+"times.json.gz")) if args.verify else {}
    for label,streams in data():
        with tempfile.TemporaryDirectory(dir=HERE,prefix=".sqlite-") as work, ExitStack() as handles:
            facts[label],times[label]=measure(label,streams,Path(work),args.verify,times.get(label),handles,args.pinned_reader)
    save(HERE/(prefix+"results.json"),facts,args.verify)
    if not args.verify:
        save(HERE/(prefix+"times.json.gz"),times,False)
