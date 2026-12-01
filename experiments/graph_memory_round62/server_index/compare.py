"""Paired replay of identical archived requests against two real durable SQLite stores."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from functools import lru_cache
from pathlib import Path
import platform
import shutil
import sqlite3
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
R62=HERE.parent
sys.path.insert(0,str(R62/"point_refill"))
from point import answer as posting_answer,frontier_rpc,Cursor,frame,vint
from run_buffer import prepare
from block_store import varints
HASH="44c663b3a19ab39ad4d8d380326a5e819c898fda1960f4d0d684c44c2cf6ae11"
EVENTS=R62/"panel/events.json.gz"
ARCHIVE=R62/"point_refill/new-frames.json.gz"
WIDTH=12
TOP="""SELECT g,n FROM pair WHERE f=? AND n>=coalesce((
SELECT n FROM pair WHERE f=? ORDER BY n DESC,g LIMIT 1 OFFSET 11),1) ORDER BY n DESC,g"""
POST_UPSERT="""INSERT INTO posting(f,js) VALUES (?,?) ON CONFLICT(f)
DO UPDATE SET js=CAST(posting.js || excluded.js AS BLOB)"""
ORDER=(("posting","frontier"),("pair","threats"),("pair","frontier"),("posting","threats"))


def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def save(p,values):
    if p.suffix==".gz":
        data=json.dumps(values,sort_keys=True,separators=(",",":")).encode()
        p.write_bytes(gzip.compress(data,mtime=0))
    else:
        p.write_text(json.dumps(values,sort_keys=True,indent=2)+"\n",encoding="utf-8")


@lru_cache(maxsize=64)
def pair_upsert(n):
    rows=",".join("(?)" for _ in range(n))
    return (f"WITH members(f) AS (VALUES {rows}) INSERT INTO pair(f,g,n) "
            "SELECT a.f,b.f,1 FROM members a CROSS JOIN members b WHERE a.f<>b.f "
            "ON CONFLICT(f,g) DO UPDATE SET n=pair.n+1")


@lru_cache(maxsize=400)
def point_sql(n):
    return "SELECT g,n FROM pair WHERE f=? AND g IN ("+",".join("?" for _ in range(n))+")"


def connect(path):
    db=sqlite3.connect(path,isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL").fetchone()
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA wal_autocheckpoint=1000")
    return db


def init(db,schema):
    db.execute("CREATE TABLE event(j INTEGER PRIMARY KEY, rev BLOB NOT NULL, members BLOB NOT NULL)")
    if schema=="posting":
        db.execute("CREATE TABLE posting(f INTEGER PRIMARY KEY,js BLOB NOT NULL)")
    else:
        db.execute("CREATE TABLE pair(f INTEGER,g INTEGER,n INTEGER NOT NULL, PRIMARY KEY(f,g)) WITHOUT ROWID")
        db.execute("CREATE INDEX pair_rank ON pair(f,n DESC,g)")


def append(db,schema,op):
    _,j,sha,files=op
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("INSERT INTO event VALUES (?,?,?)",(j,bytes.fromhex(sha),varints(files)))
        if schema=="posting":
            ptr=vint(j)
            db.executemany(POST_UPSERT,((f,ptr) for f in files))
        else:
            db.execute(pair_upsert(len(files)),files)
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def materialized(db,req):
    cur=Cursor(req[5:])
    anchor=cur.number()-1
    if req[4]==4:
        cur.done()
        rows=db.execute(TOP,(anchor,anchor)).fetchall()
        ans=frame(b"\0"+frontier_rpc.encode(dict(rows)))
        return ans,1,len(rows),0
    assert req[4]==5
    rivals=[]
    last=-1
    for _ in range(cur.number()):
        last+=1+cur.number()
        rivals.append(last)
    cur.done()
    seen={}
    calls=0
    for j in range(0,len(rivals),400):
        keys=rivals[j:j+400]
        seen.update(db.execute(point_sql(len(keys)),(anchor,*keys)))
        calls+=1
    ans=frame(b"\0"+b"".join(vint(seen.get(x,0)) for x in rivals))
    return ans,calls,len(seen),0


def posting(db,req):
    ans,work=posting_answer(db,req)
    return (ans,work["posting_calls"]+work["body_calls"],work["posting_rows"]+work["body_rows"],
            work["posting_bytes"]+work["body_bytes"])


def footprint(db,p):
    # The system Python SQLite lacks dbstat. The installed read-only CLI has it.
    cli=shutil.which("sqlite3")
    script="SELECT name,count(*),sum(pgsize) FROM dbstat GROUP BY name ORDER BY name"
    try:
        answers=db.execute(script).fetchall()
    except sqlite3.OperationalError as ex:
        if not cli or "no such table" not in str(ex):
            raise
        report=subprocess.run([cli,"-readonly",str(p),script],capture_output=True,check=True,text=True)
        answers=[r.split("|") for r in report.stdout.splitlines()]
    owners={str(name):dict(pages=int(n),bytes=int(b)) for name,n,b in answers}
    size=db.execute("PRAGMA page_size").fetchone()[0]
    pages=db.execute("PRAGMA page_count").fetchone()[0]
    free=db.execute("PRAGMA freelist_count").fetchone()[0]
    assert p.stat().st_size==size*pages and sum(v["pages"] for v in owners.values())+free==pages
    return dict(file_bytes=p.stat().st_size,page_size=size,pages=pages,free_pages=free,owners=owners)


def checkpoint(db,p,schema):
    wal=Path(str(p)+"-wal")
    pre=dict(wal=wal.stat().st_size if wal.exists() else 0,db=p.stat().st_size)
    t=perf_counter_ns()
    ck=db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    elapsed=perf_counter_ns()-t
    assert ck==(0,0,0)
    state=footprint(db,p)
    table="posting" if schema=="posting" else "pair"
    state["rows"]=db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0]
    state["events"]=db.execute("SELECT COUNT(*) FROM event").fetchone()[0]
    return dict(before=pre,checkpoint_ns=elapsed,after=state)


def plans(db,schema):
    if schema=="pair":
        queries=[(TOP,(1,1)),(point_sql(3),(1,2,3,4))]
    else:
        queries=[("SELECT js FROM posting WHERE f=?",(1,)),
                 ("SELECT members FROM event WHERE j IN (?,?)",(1,2)),
                 ("SELECT f,js FROM posting WHERE f IN (?,?,?)",(1,2,3))]
    out=[{"sql":s,"plan":[r[3] for r in db.execute("EXPLAIN QUERY PLAN "+s,p)]} for s,p in queries]
    if schema=="pair":
        assert sum("COVERING INDEX pair_rank" in text for text in out[0]["plan"])==2
        assert all("TEMP" not in text for text in out[0]["plan"])
        assert any("PRIMARY KEY" in p for p in out[1]["plan"])
    return out


def capture(path,ops,arch,schema):
    read_graph=materialized if schema=="pair" else posting
    fence=sum(o[0]=="w" for o in ops)//2
    i=0
    seen=0
    start=perf_counter_ns()
    db=connect(path)
    init(db,schema)
    while seen<fence:
        if ops[i][0]=="w":
            append(db,schema,ops[i])
            seen+=1
        i+=1
    build_ns=perf_counter_ns()-start
    initial=checkpoint(db,path,schema)
    db.close()
    start=perf_counter_ns()
    db=connect(path)
    loaded=db.execute("SELECT MAX(j) FROM event").fetchone()[0]
    open_ns=perf_counter_ns()-start
    assert (0 if loaded is None else loaded+1)==fence
    # Prepare frame bytes outside measured server operation.
    requests=[(r,bytes.fromhex(r[3]),bytes.fromhex(r[4])) for r in arch["rows"]]
    reads=[]
    writes=[]
    j=0
    tx,rx=hashlib.sha256(),hashlib.sha256()
    for op in ops[i:]:
        if op[0]=="w":
            start=perf_counter_ns()
            append(db,schema,op)
            elapsed=perf_counter_ns()-start
            count=len(op[3])
            writes.append([elapsed,count,count*(count-1)])
            seen+=1
            continue
        row,req,expected=requests[j]
        j+=1
        assert row[:2]==[seen,op[1]]
        if not req:
            reads.append([0,0,0,0,0,0,0])
            continue
        start=perf_counter_ns()
        answer,ncalls,nrows,blob=read_graph(db,req)
        duration=perf_counter_ns()-start
        assert answer==expected
        tx.update(req)
        rx.update(answer)
        if schema=="posting":
            cost=row[6]
            assert ncalls==cost.get("posting_calls",0)+cost.get("body_calls",0)
            assert nrows==cost.get("posting_rows",0)+cost.get("body_rows",0)
            assert blob==cost.get("posting_bytes",0)+cost.get("body_bytes",0)
        reads.append([duration,req[4],len(req),len(answer),ncalls,nrows,blob])
    assert j==len(requests)
    assert (tx.hexdigest(),rx.hexdigest())==(arch["tx_sha"],arch["rx_sha"])
    final=checkpoint(db,path,schema)
    qplans=plans(db,schema)
    db.close()
    return dict(reads=reads,writes=writes,build_ns=build_ns,open_ns=open_ns,initial=initial,
                final=final,plan=qplans,tx=tx.hexdigest(),rx=rx.hexdigest())


def aggregate(raw):
    out={}
    for key,trial in raw["runs"].items():
        block,schema,method,repo=key.split("/",3)
        dest=out.setdefault("/".join((block,schema,method)),Counter())
        dest.update(build_ns=trial["build_ns"],open_ns=trial["open_ns"],
                    initial_checkpoint_ns=trial["initial"]["checkpoint_ns"],
                    final_checkpoint_ns=trial["final"]["checkpoint_ns"])
        for phase in ("initial","final"):
            f=trial[phase]["after"]
            dest.update({phase+"_file_bytes":f["file_bytes"],phase+"_rows":f["rows"],phase+"_events":f["events"],
                         phase+"_wal_precheckpoint":trial[phase]["before"]["wal"]})
            for name,part in f["owners"].items():
                dest[phase+"_"+name+"_bytes"]+=part["bytes"]
        dest["queries"]+=len(trial["reads"])
        for ns,op,req,reply,calls,rows,blob in trial["reads"]:
            if op:
                lab="point" if op==5 else "frontier"
                dest.update({lab+"_ns":ns,lab+"_rpc":1,"rpc":1,"sql_calls":calls,"sql_rows":rows,
                             "sql_blob_bytes":blob,"wire":req+reply,"read_ns":ns})
        for ns,files,pairs in trial["writes"]:
            dest.update(write_ns=ns,writes=1,co_file_updates=files,pair_updates=pairs)
    for v in out.values():
        v["online_ns"]=v["read_ns"]+v["write_ns"]
        assert v["queries"]==756
    return out


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    hp=hashlib.sha256((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()
    assert hp==HASH
    hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (EVENTS,ARCHIVE)}
    archive=HERE/"runs.json.gz"
    if not args.verify:
        frames=read(ARCHIVE)["cases"]
        workloads={repo:prepare(stream,"B")[0] for repo,stream in read(EVENTS).items()}
        raw=dict(protocol=hp,sources=hashes,sqlite=sqlite3.sqlite_version,python=platform.python_version(),
                 os=platform.platform(),read_fields=["wall_ns","opcode","request_B","reply_B","sql_calls",
                 "returned_sql_rows","returned_source_blob_B"],write_fields=["wall_ns","files","directed_pair_increments"],
                 runs={},order=[])
        with TemporaryDirectory(dir=HERE) as tmp, patch.object(frontier_rpc,"K",WIDTH):
            p=Path(tmp)/"source.sqlite"
            names=list(workloads)
            for block in range(3):
                order=names[block:]+names[:block]
                for pos,repo in enumerate(order):
                    shift=(block+pos)%4
                    variants=ORDER[shift:]+ORDER[:shift]
                    if (block+pos)%2:
                        variants=tuple(reversed(variants))
                    for schema,method in variants:
                        key=f"{block}/{schema}/{method}/{repo}"
                        raw["order"].append(key)
                        previous=frames[f"new/1024/12/{method}/{repo}"]
                        raw["runs"][key]=capture(p,workloads[repo],previous,schema)
                        p.unlink()
                print("Completed paired block",block+1,flush=True)
        save(archive,raw)
    raw=read(archive)
    assert raw["sources"]==hashes and raw["protocol"]==hp and len(raw["runs"])==72
    result=aggregate(raw)
    if args.verify:
        assert read(HERE/"results.json")==result
    else:
        save(HERE/"results.json",result)
    for b in range(3):
        for s,m in ORDER:
            r=result[f"{b}/{s}/{m}"]
            print(b,s,m,r["rpc"],round(r["read_ns"]/1e6,2),round(r["write_ns"]/1e6,2),
                  r["initial_file_bytes"],r["final_file_bytes"])


if __name__=="__main__":
    main()
