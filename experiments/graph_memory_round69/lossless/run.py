"""Fit, verify and time all lossless SQLite layouts on the registered frozen workload."""
import argparse
from collections import Counter
from contextlib import ExitStack
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import sqlite3
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from storage import HERE,H,K,PLANS,archive_prepare,cut,encode_list,head_ids,parse_pairs,prepare,query,source
from plans import build
from reach import postings

bench_spec=importlib.util.spec_from_file_location("r69_archive_bench",HERE.parent/"archive"/"bench.py")
archive_bench=importlib.util.module_from_spec(bench_spec)
bench_spec.loader.exec_module(archive_bench)
data,workload=archive_bench.data,archive_bench.workload


def packet(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()


def persist(name,value,verify):
    path=HERE/name
    if verify:
        raw=path.read_bytes()
        assert json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)==value,name
    else:
        raw=packet(value)+b"\n" if name.endswith(".gz") else (json.dumps(value,sort_keys=True,indent=2)+"\n").encode()
        path.write_bytes(gzip.compress(raw,compresslevel=9,mtime=0) if name.endswith(".gz") else raw)


def percentile(v,p):
    assert v
    ordered=sorted(v)
    return ordered[(p*len(v)-1)//100]


def summarize(v):
    return {"p50_us":round(median(v)/1000,3),"p95_us":round(percentile(v,95)/1000,3)}


def validate_rows(db,streams,mode):
    raw_hash=hashlib.sha256()
    stats=Counter()
    base=archive_prepare(streams,"promotion_blob")[1] if mode in ("exceptions","all_promotions") else []
    deltas={(s,t):dict(parse_pairs(b)) for s,t,b in base}
    for s,t,blob in db.execute("SELECT s,t,b FROM body ORDER BY s,t"):
        den,paths=streams[s][t]
        raw=source(blob,mode)
        canonical=encode_list((den,*paths))
        assert raw==canonical,(s,t,mode)
        raw_hash.update(encode_list((s,t,len(raw)))+raw)
        stats.update(rows=1,canonical_bytes=len(raw),body_bytes=len(blob),extra_bytes=len(blob)-len(raw))
        if mode!="raw":
            start,end=cut(blob)
            stats["prefix_bytes"]+=start
            stats["index_bytes"]+=end-start
            if mode in ("exceptions","all_promotions"):
                extras=dict(parse_pairs(blob[start:end]))
                expected=deltas.get((s,t),{})
                if mode=="exceptions":
                    expected={p:d for p,d in expected.items() if p not in paths[:K]}
                assert extras==expected
                stats["pairs"]+=len(extras)
                stats["events_with_pairs"]+=bool(extras)
    assert stats["rows"]==sum(map(len,streams))
    return {**stats,"source_sha256":raw_hash.hexdigest()}


def diagnostic(streams,requests):
    counts=Counter()
    witness=None
    for (s,l,r,p),gold in sorted(requests,key=lambda pair:tuple(-1 if x is None else x for x in pair[0])):
        window=streams[s][l:r+1]
        head={addr for _,ps in window for addr in ps[:K]}
        if p is None:
            counts["set_requests"]+=1
            absent=sorted(set(gold)-head)
            assert head.issubset(gold)
            counts["wrong_sets"]+=bool(absent)
            counts["omitted_memberships"]+=len(absent)
            if absent and witness is None:
                target=absent[0]
                alternate=1+max(x for _,ps in window for x in ps)
                changed=[(d,tuple(alternate if x==target else x for x in ps)) for d,ps in window]
                assert [(d,tuple(ps[:K])) for d,ps in window]==[(d,ps[:K]) for d,ps in changed]
                exact=postings(changed,K)
                assert exact==(set(gold)-{target})|{alternate}
                witness=dict(session=s,left=l,right=r,file=target,unseen_replacement=alternate,
                             full=[list(ps) for _,ps in window],same_head=[list(ps[:K]) for _,ps in window])
        else:
            counts["membership_queries"]+=1
            counts["false_negative"]+=gold and p not in head
            counts["false_positive"]+=not gold and p in head
    return {"counts":dict(counts),"indistinguishable_head_witness":witness}


def pass_queries(db,mode,requests,record):
    out={"all":[],"point":[]}
    for q,gold in requests:
        if record:
            began=perf_counter_ns()
            got=query(db,mode,q)
            ns=perf_counter_ns()-began
            out["all" if q[3] is None else "point"].append(ns)
        else:
            got=query(db,mode,q)
        assert gold==got,(q,gold,got)
    return out


def orders():
    base=[PLANS[i:]+PLANS[:i] for i in range(3)]
    return base+[tuple(reversed(o)) for o in base]


def measure(streams,folder,handles,measured,verify):
    requests=workload(streams)
    results={}
    dbs={}
    times=measured if verify else {}
    for mode in PLANS:
        prep_ns=[]
        writes=[]
        for i in range(1 if verify else 3):
            path=folder/f"{mode}-{i}.sqlite"
            t0=perf_counter_ns()
            states,rows=prepare(streams,mode)
            t1=perf_counter_ns()
            build(path,"raw",states,rows)
            t2=perf_counter_ns()
            prep_ns.append(t1-t0)
            writes.append(t2-t1)
        handle=sqlite3.connect(path)
        dbs[mode]=handle
        handles.callback(handle.close)
        handle.execute("PRAGMA query_only=ON")
        handle.execute("PRAGMA cache_size=-4096")
        assert handle.execute("PRAGMA integrity_check").fetchone()==("ok",)
        handle.execute("BEGIN")
        assert handle.execute("SELECT count(*) FROM state").fetchone()[0]==len(states)
        result=validate_rows(handle,streams,mode)
        result["sqlite_bytes"]=path.stat().st_size
        pass_queries(handle,mode,requests,False)
        results[mode]=result
        if not verify:
            times[mode]={"prepare_ns":prep_ns,"write_ns":writes,"blocks":[]}
    if not verify:
        for order in orders():
            for mode in order:
                times[mode]["blocks"].append(pass_queries(dbs[mode],mode,requests,True))
    for mode in PLANS:
        tm=times[mode]
        assert len(tm["blocks"])==6 and len(tm["prepare_ns"])==len(tm["write_ns"])==3
        result=results[mode]
        for key in ("all","point"):
            v=[x for block in tm["blocks"] for x in block[key]]
            n=sum((q[3] is None)==(key=="all") for q,_ in requests)
            assert len(v)==n*6
            result[key]={"queries":n,**summarize(v),
                         "block_p95_us":[round(percentile(block[key],95)/1000,3) for block in tm["blocks"]]}
        result["prepare_ms"]=round(median(tm["prepare_ns"])/1e6,4)
        result["build_commit_ms"]=round(median(tm["write_ns"])/1e6,4)
    hashes={v["source_sha256"] for v in results.values()}
    assert len(hashes)==1
    return dict(plans=results,head_only=diagnostic(streams,requests),n_requests=len(requests),
                request_digest=hashlib.sha256(json.dumps(requests,separators=(",",":")).encode()).hexdigest()),times


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    timings=json.loads(gzip.decompress((HERE/"times.json.gz").read_bytes())) if args.verify else {}
    outputs={}
    for label,streams in data():
        with TemporaryDirectory(dir=HERE,prefix=".sqlite-") as tmp, ExitStack() as handles:
            outputs[label],timings[label]=measure(streams,Path(tmp),handles,timings.get(label),args.verify)
        print(label,[(n,v["all"]["p95_us"],v["body_bytes"]) for n,v in outputs[label]["plans"].items()],flush=True)
    persist("results.json",outputs,args.verify)
    if not args.verify:
        persist("times.json.gz",timings,False)
        persist("environment.json",{"python":platform.python_version(),"sqlite":sqlite3.sqlite_version,
                                    "platform":platform.platform(),"architecture":platform.machine(),
                                    "six_orders":orders()},False)
