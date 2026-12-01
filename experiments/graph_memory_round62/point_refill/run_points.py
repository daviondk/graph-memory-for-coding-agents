"""Paired physical SQLite + TCP replay of point refinement versus complete boundary refills."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import gzip
import json
import platform
import shutil
import sqlite3

from point import Partial, endpoint, R61, frontier_rpc
from run_buffer import BlockStore, load, prepare, PANELS, EXP

HERE=Path(__file__).resolve().parent
PROTO="669057ed7e2206329532cebdd222877b2e7f41dd9c310427cc9ddee0c33b378f"
METHODS=("frontier","threats","all_touched","one_query")


def write(path, obj):
    content=json.dumps(obj,sort_keys=True,indent=None if path.suffix==".gz" else 2,
                       separators=(",",":") if path.suffix==".gz" else None).encode()
    path.write_bytes(gzip.compress(content,mtime=0) if path.suffix==".gz" else content+b"\n")


def play(path,ops,params,reader_class=Partial):
    cap,width,method=params
    reader=reader_class(cap,method,width)
    rows=[]
    rank_hash=sha256()
    with closing(BlockStore(path,"filelist")) as db, patch.object(frontier_rpc,"K",width):
        with endpoint(path) as (exchange,ledger,sql):
            for op in ops:
                if op[0]=="w":
                    assert db.append(*op[1:])
                    reader.update(op[3])
                    continue
                _,f,tie,prior,gold=op
                ranked,reason,req,res=reader.query(f,tie,prior,exchange)
                assert ranked==gold and reader.cache.size<=cap
                rank_hash.update((json.dumps(ranked,separators=(",",":"))+"\n").encode())
                rows.append([db.next_id,f,reason,req.hex(),res.hex(),reader.cache.size])
        tx,rx,wire=ledger.seal()
        costs=iter(sql)
        for row in rows:
            if row[3]:
                row.append(next(costs))
        assert next(costs,None) is None
        assert wire["req"]+wire["reply"]==sum((len(r[3])+len(r[4]))//2 for r in rows)
    case=dict(rows=rows,rank_sha=rank_hash.hexdigest(),tx_sha=tx,rx_sha=rx,peak=reader.cache.peak)
    if reader_class is not Partial:
        case["client_work"]=dict(reader.work)
    return case


def study(job,methods=METHODS,reader_class=Partial,scratch=HERE,widths=(8,12)):
    panel,repo,stream=job
    ops,oracle=prepare(stream,"B")
    fence=sum(o[0]=="w" for o in ops)//2
    cases={}
    with TemporaryDirectory(dir=scratch,prefix="point-") as tmp:
        base=Path(tmp)/"middle.sqlite"
        target=Path(tmp)/"run.sqlite"
        start=0
        with closing(BlockStore(base,"filelist",True)) as db:
            while db.next_id<fence:
                op=ops[start]
                if op[0]=="w":
                    assert db.append(*op[1:])
                start+=1
            assert db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()==(0,0,0)
        for cap in (1024,4096):
            for width in widths:
                for method in methods:
                    shutil.copyfile(base,target)
                    key=f"{panel}/{cap}/{width}/{method}/{repo}"
                    cases[key]=play(target,ops[start:],(cap,width,method),reader_class)
                    cases[key].update(head=stream[-1][0],oracle=oracle)
                    target.unlink()
    return cases


def integrity(raw, ref):
    shared=0
    for key,case in raw["cases"].items():
        panel,cap,width,method,repo=key.split("/",4)
        control=raw["cases"][f"{panel}/{cap}/{width}/frontier/{repo}"]
        assert case["rank_sha"]==control["rank_sha"]
        assert len(case["rows"])==len(control["rows"])
        if method!="frontier" or panel in ("new","confirmation"):
            continue
        old=ref[f"{panel}/{cap}/lexicographic/{width}/{repo}"]
        assert case["rank_sha"]==old["rank_sha"]
        for a,b in zip(case["rows"],old["rows"],strict=True):
            # Labels "local" / "local_tie" differ, frames, size and SQLite costs must match.
            assert a[:2]==b[:2] and a[3:]==b[3:]
            shared+=1
    return shared


def aggregate(raw):
    groups={}
    for key,case in raw["cases"].items():
        panel,cap,width,method,repo=key.split("/",4)
        group=groups.setdefault("/".join((panel,cap,width,method)),dict(total=Counter(),projects={}))
        c=Counter()
        for row in case["rows"]:
            c["queries"]+=1
            c[row[2]]+=1
            c["request"]+=len(row[3])//2
            c["reply"]+=len(row[4])//2
            if row[3]:
                c["calls"]+=1
                sql=row[6]
                c["sql_bytes"]+=sql.get("posting_bytes",0)+sql.get("body_bytes",0)
                c["sql_calls"]+=sql.get("posting_calls",0)+sql.get("body_calls",0)
                c["targets"]+=sql.get("point_targets",0)
        c["wire"]=c["request"]+c["reply"]
        group["projects"][repo]=dict(c,peak=case["peak"])
        group["total"].update(c)
    return groups


def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--new",action="store_true",help="Run the independent R62 panel.")
    group.add_argument("--confirmation",action="store_true",help="Follow-up replication on the separate confirmation panel.")
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--workers",type=int,default=3)
    args=parser.parse_args()
    assert sha256((HERE/"PROTOCOL.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==PROTO
    panels=({"confirmation":HERE.parent/"confirmation/events.json.gz"} if args.confirmation else
            {"new":HERE.parent/"panel/events.json.gz"} if args.new else
            {g:EXP/p/"events.json.gz" for g,p in PANELS.items()})
    sources={g:sha256(p.read_bytes()).hexdigest() for g,p in panels.items()}
    prefix="confirm-" if args.confirmation else "new-" if args.new else ""
    fp=HERE/(prefix+"frames.json.gz")
    stats=HERE/(prefix+"results.json")
    ref={} if prefix else load(R61/"frontier_buffer/frames.json.gz")["cases"]
    if args.verify:
        raw=load(fp)
        assert raw["sources"]==sources and raw["protocol"]==PROTO
        assert integrity(raw,ref)==raw["baseline_checks"]
        assert len(raw["cases"])==16*sum(len(load(p)) for p in panels.values())
        assert aggregate(raw)==load(stats)
        print("verified",len(raw["cases"]),"physical replays;",raw["baseline_checks"],"archived frames")
        return
    jobs=[(g,r,events) for g,p in panels.items() for r,events in load(p).items()]
    raw=dict(protocol=PROTO,sources=sources,python=platform.python_version(),sqlite=sqlite3.sqlite_version,cases={})
    with ProcessPoolExecutor(max_workers=args.workers) as workers:
        for cases in workers.map(study,jobs):
            raw["cases"].update(cases)
    raw["baseline_checks"]=integrity(raw,ref)
    write(fp,raw)
    write(stats,aggregate(raw))
    print("completed",len(raw["cases"]),"physical replays;",raw["baseline_checks"],"archived frames")

if __name__=="__main__":
    main()
