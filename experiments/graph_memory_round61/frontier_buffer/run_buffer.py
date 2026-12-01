"""Paired physical RPC replay with predeclared candidate-list widths and a constant output k."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import platform
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
sys.path.insert(0,str(HERE.parent/"frontier_cache"))
from certificates import Client
from run_cache import BlockStore, endpoint, frontier_rpc, load, prepare

PANELS={"r60":"graph_memory_round60/panel","r59":"graph_memory_round59/holdout",
        "replication":"graph_memory_round57/replication","seed_pair":"graph_memory_round57/seed_pair"}
WIDTHS=(8,12,16,32)
CAPS=(1024,4096)
METHODS=("known","scalar","lexicographic")
HASH="17fddd0edbd85dab4d6827590c69b5cdd526ea506e656795656eceb9cb48a3ea"


def fingerprint(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


class Buffered(Client):
    def __init__(self, budget, method, width):
        super().__init__(budget,method)
        self.width=width

    def put(self, f, scores, base, extra, refresh):
        # A fresh packet contains either all positive IDs or the complete boundary of k'.
        # The local certificate still compares against the eighth exact score.
        if refresh:
            base=0 if len(scores)<self.width else min(scores.values())-1
        super().put(f,scores,base,extra,refresh)


def play(db_path, ops, cap, method, width):
    client=Buffered(cap,method,width)
    rows=[]
    rank_sha=hashlib.sha256()
    with closing(BlockStore(db_path,"filelist")) as db, patch.object(frontier_rpc,"K",width):
        with endpoint(db_path) as (fetch, ledger, source):
            for op in ops:
                if op[0]=="w":
                    assert db.append(*op[1:])
                    client.update(op[3])
                    continue
                _,f,tie,prior,gold=op
                ranked,reason,req,res=client.query(f,tie,prior,fetch)
                assert gold==ranked and client.cache.size<=cap
                rank_sha.update((json.dumps(ranked,separators=(",",":"))+"\n").encode())
                rows.append([db.next_id,f,reason,req.hex(),res.hex(),client.cache.size])
        tx,rx,work=ledger.seal()
        it=iter(source)
        for row in rows:
            if row[3]:
                row.append(next(it))
        assert next(it,None) is None
        assert work["req"]+work["reply"]==sum((len(r[3])+len(r[4]))//2 for r in rows)
    return dict(rows=rows,rank_sha=rank_sha.hexdigest(),tx_sha=tx,rx_sha=rx,
                peak=client.cache.peak,cache_work=dict(client.work))


def study(job):
    panel,repo,stream=job
    cases={}
    ops,digest=prepare(stream,"B")
    fence=sum(o[0]=="w" for o in ops)//2
    with TemporaryDirectory(dir=HERE) as tmp:
        base=Path(tmp)/"middle.sqlite"
        target=Path(tmp)/"source.sqlite"
        i=0
        with closing(BlockStore(base,"filelist",True)) as db:
            while db.next_id<fence:
                if ops[i][0]=="w":
                    assert db.append(*ops[i][1:])
                i+=1
            assert db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()==(0,0,0)
        for width in WIDTHS:
            for cap in CAPS:
                for method in METHODS:
                    shutil.copyfile(base,target)
                    key=f"{panel}/{cap}/{method}/{width}/{repo}"
                    cases[key]=play(target,ops[i:],cap,method,width)
                    cases[key]["oracle"]=digest
                    target.unlink()
    return cases


def traffic(r):
    return (len(r[3])+len(r[4]))//2


def summarize(raw):
    groups={}
    for key,c in raw["cases"].items():
        panel,cap,method,width,repo=key.split("/",4)
        group=groups.setdefault("/".join((panel,cap,method,width)),dict(projects={},total=Counter()))
        old=raw["cases"][f"{panel}/{cap}/{method}/8/{repo}"]["rows"]
        s=Counter()
        for row,ref in zip(c["rows"],old,strict=True):
            assert row[:2]==ref[:2]
            s.update(queries=1,wire=traffic(row),calls=int(bool(row[3])),
                     request=len(row[3])//2,reply=len(row[4])//2)
            s[row[2]]+=1
            if row[3]:
                sql=row[6]
                s["sql_bytes"]+=sql.get("posting_bytes",0)+sql.get("body_bytes",0)
                s["sql_calls"]+=sql.get("posting_calls",0)+sql.get("body_calls",0)
            pattern="both" if row[3] and ref[3] else "added" if row[3] else "avoided" if ref[3] else "neither"
            s[pattern+"_count"]+=1
            s[pattern+"_delta"]+=traffic(row)-traffic(ref)
        s["delta_vs_8"]=s["wire"]-sum(traffic(r) for r in old)
        assert s["delta_vs_8"]==sum(s.get(k+"_delta",0) for k in ("both","added","avoided"))
        group["projects"][repo]=dict(s,peak=c["peak"])
        group["total"].update(s)
    return groups


def reference(raw):
    previous={}
    for filename in ("frames.json.gz","transfer-frames.json.gz"):
        previous.update(load(HERE.parent/"frontier_cache"/filename)["cases"])
    checked=0
    for key,c in raw["cases"].items():
        panel,cap,m,width,repo=key.split("/",4)
        refkey=f"{panel}/{cap}/{m}/{repo}"
        if width!="8" or refkey not in previous:
            continue
        old=previous[refkey]
        assert c["rank_sha"]==old["rank_sha"] and c["peak"]==old["peak"]
        for row,r in zip(c["rows"],old["records"],strict=True):
            assert row[:6]==[r[n] for n in ("prefix","anchor","reason","req","reply","resident")]
            if row[3]:
                assert row[6]==r["sql"]
            checked+=1
    return checked


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--workers",type=int,default=3)
    args=parser.parse_args()
    protocol=(HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")
    assert hashlib.sha256(protocol).hexdigest()==HASH
    paths={g:EXP/d/"events.json.gz" for g,d in PANELS.items()}
    inputs={k:fingerprint(p) for k,p in paths.items()}
    archive=HERE/"frames.json.gz"
    if not args.verify:
        raw=dict(protocol=HASH,sources=inputs,python=platform.python_version(),sqlite=sqlite3.sqlite_version,cases={})
        jobs=[(g,name,rows) for g,path in paths.items() for name,rows in load(path).items()]
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            for result in pool.map(study,jobs):
                raw["cases"].update(result)
                print("Completed",len(raw["cases"]),"physical replays",flush=True)
        archive.write_bytes(gzip.compress(json.dumps(raw,separators=(",",":"),sort_keys=True).encode(),mtime=0))
    raw=load(archive)
    assert raw["protocol"]==HASH and raw["sources"]==inputs and len(raw["cases"])==576
    n=reference(raw)
    summary=summarize(raw)
    out=HERE/"results.json"
    if args.verify:
        assert json.loads(out.read_bytes())==summary
    else:
        out.write_text(json.dumps(summary,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print("Archived width=8 matches",n,"query records")


if __name__=="__main__":
    main()
