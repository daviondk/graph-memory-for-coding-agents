"""One physical TCP/SQLite session at a time; deferred validation outside all timed loops."""
import argparse
from collections import Counter
from contextlib import closing,contextmanager
import gzip
import hashlib
import json
from pathlib import Path
import platform
import shutil
import socket
import socketserver
import sqlite3
import statistics
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter_ns, thread_time_ns, sleep
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
sys.path.insert(0,str(HERE.parent/"frontier_buffer"))
from run_buffer import Buffered,BlockStore,frontier_rpc,prepare
from frontier_rpc import frame, vint, receive, decode, best

MODES=("full","lex8","lex12","lex16")
HASH="b8ced7b98601ca9d30a85f0feea3e8543165b9b339659da3957979a448250163"
READ_FIELDS=["wall_ns","cpu_ns","request_bytes","reply_bytes","server_wall_ns","server_cpu_ns",
             "server_wait_ns","posting_bytes","body_bytes","posting_calls","body_calls","reason"]
WRITE_FIELDS=["source_wall_ns","source_cpu_ns","client_wall_ns","client_cpu_ns"]
SOURCE=EXP/"graph_memory_round60/panel/events.json.gz"


def load(path):
    return json.loads(gzip.decompress(path.read_bytes())) if path.suffix==".gz" else json.loads(path.read_bytes())


def save(path,data):
    if path.suffix==".gz":
        body=json.dumps(data,sort_keys=True,separators=(",",":")).encode()
        path.write_bytes(gzip.compress(body,mtime=0))
    else:
        path.write_text(json.dumps(data,sort_keys=True,indent=2)+"\n",encoding="utf-8")


@contextmanager
def service(path,delay):
    observed=[]
    errors=[]
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            try:
                self.request.settimeout(20)
                self.request.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,isolation_level=None)) as db:
                    db.execute("PRAGMA query_only=ON")
                    self.request.sendall(b"R")  # Exclude accept/initial SQLite open from online timing.
                    while (request:=receive(self.request,eof=True)) is not None:
                        w=perf_counter_ns()
                        c=thread_time_ns()
                        reply,sql=frontier_rpc.answer(db,request)
                        cpu=thread_time_ns()-c
                        server=perf_counter_ns()-w
                        waited=0
                        if delay:
                            start=perf_counter_ns()
                            sleep(delay/1000)
                            waited=perf_counter_ns()-start
                        self.request.sendall(reply)
                        observed.append((request,reply,sql,server,cpu,waited))
            except BaseException as e:
                errors.append(str(e))

    with socketserver.TCPServer(("127.0.0.1",0),Handler) as listener:
        listener.timeout=20
        worker=Thread(target=listener.handle_request)
        worker.start()
        try:
            with closing(socket.create_connection(listener.server_address,timeout=20)) as client:
                client.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                assert client.recv(1)==b"R"
                def fetch(f,tie,prior):
                    req=frame(bytes([4])+vint(f+1))
                    client.sendall(req)
                    reply=receive(client)
                    decoded,mode=decode(reply)
                    return best(decoded,f,tie,prior),req,reply,mode
                yield fetch,observed
        finally:
            worker.join(21)
            if worker.is_alive() or errors:
                raise RuntimeError((worker.is_alive(),errors))


def capture(p,ops,mode,delay):
    width=2**63 if mode=="full" else int(mode[3:])
    cache=Buffered(1024,"full_map" if mode=="full" else "lexicographic",width)
    captures=[]
    writes=[]
    with closing(BlockStore(p,"filelist")) as db, patch.object(frontier_rpc,"K",width):
        with service(p,delay) as (fetch,observed):
            t0=perf_counter_ns()
            for op in ops:
                if op[0]=="w":
                    _,j,sha,files=op
                    a=perf_counter_ns()
                    c=thread_time_ns()
                    success=db.append(j,sha,files)
                    wcpu=thread_time_ns()-c
                    wwall=perf_counter_ns()-a
                    if not success:
                        raise ValueError("append failed")
                    a=perf_counter_ns()
                    c=thread_time_ns()
                    cache.update(files)
                    ucpu=thread_time_ns()-c
                    uwall=perf_counter_ns()-a
                    writes.append([wwall,wcpu,uwall,ucpu])
                else:
                    _,f,tie,prior,gold=op
                    a=perf_counter_ns()
                    c=thread_time_ns()
                    rank,why,request,reply=cache.query(f,tie,prior,fetch)
                    cpu=thread_time_ns()-c
                    wall=perf_counter_ns()-a
                    captures.append((rank,gold,why,request,reply,wall,cpu))
            all_wall=perf_counter_ns()-t0
    # All assertions, ledger cross-checks, statistics and JSON conversion are outside timers.
    actual=iter(observed)
    rows=[]
    rank_hash=hashlib.sha256()
    tx=hashlib.sha256()
    rx=hashlib.sha256()
    for rank,gold,why,req,reply,wall,cpu in captures:
        assert rank==gold
        rank_hash.update((json.dumps(rank,separators=(",",":"))+"\n").encode())
        sql={}
        ss=sc=sw=0
        if req:
            outbound,inbound,sql,ss,sc,sw=next(actual)
            assert outbound==req and inbound==reply
            tx.update(req)
            rx.update(reply)
        rows.append([wall,cpu,len(req),len(reply),ss,sc,sw,sql.get("posting_bytes",0),
                     sql.get("body_bytes",0),sql.get("posting_calls",0),sql.get("body_calls",0),why])
    assert next(actual,None) is None
    measured=sum(r[0] for r in rows)+sum(r[0]+r[2] for r in writes)
    assert all_wall>=measured
    return dict(rows=rows,writes=writes,all_wall_ns=all_wall,
                rank_sha=rank_hash.hexdigest(),tx_sha=tx.hexdigest(),rx_sha=rx.hexdigest())


def percentile(xs,q):
    # Nearest rank.
    from math import ceil
    return sorted(xs)[max(0,ceil(q*len(xs))-1)]


def summarize(raw):
    result={}
    for b in range(3):
        for delay in (0,2):
            for mode in MODES:
                group=[v for k,v in raw["runs"].items() if k.startswith(f"{b}/{delay}/{mode}/")]
                assert len(group)==6
                rows=sum((p["rows"] for p in group),[])
                writes=sum((p["writes"] for p in group),[])
                sums=Counter({f:sum(r[i] for r in rows) for i,f in enumerate(READ_FIELDS[:-1])})
                sums.update({f:sum(r[i] for r in writes) for i,f in enumerate(WRITE_FIELDS)})
                times=[r[0] for r in rows]
                waits=[r[6] for r in rows if r[2]]
                sums.update(queries=len(rows),calls=len(waits),all_wall_ns=sum(r["all_wall_ns"] for r in group),
                            mean_read_ns=sum(times)/len(times),p50_read_ns=percentile(times,.5),
                            p95_read_ns=percentile(times,.95),p50_sleep_ns=percentile(waits,.5),
                            online_ns=sums["wall_ns"]+sums["client_wall_ns"],
                            app_bytes=sums["request_bytes"]+sums["reply_bytes"])
                assert len(times)==485
                result[f"{b}/{delay}/{mode}"]=dict(sums)
    return result


def verify_refs(raw):
    previous=load(HERE.parent/"frontier_cache/frames.json.gz")["cases"]
    buffers=load(HERE.parent/"frontier_buffer/frames.json.gz")["cases"]
    counter=Counter()
    for key,v in raw["runs"].items():
        block,delay,mode,repo=key.split("/",3)
        if mode=="full":
            p=previous[f"r60/1024/full_map/{repo}"]
            infos=[(r["reason"],r["req"],r["reply"]) for r in p["records"]]
        else:
            p=buffers[f"r60/1024/lexicographic/{mode[3:]}/{repo}"]
            infos=[(r[2],r[3],r[4]) for r in p["rows"]]
        assert all(v[f]==p[f] for f in ("rank_sha","tx_sha","rx_sha"))
        for r,(why,a,b) in zip(v["rows"],infos,strict=True):
            assert [r[2],r[3],r[-1]]==[len(a)//2,len(b)//2,why]
        counter["runs"]+=1
        counter["reads"]+=len(v["rows"])
    return dict(counter)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    protocol=(HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")
    assert hashlib.sha256(protocol).hexdigest()==HASH
    source_hash=hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    archive=HERE/"runs.json.gz"
    if not args.verify:
        raw=dict(protocol=HASH,source=source_hash,read_fields=READ_FIELDS,write_fields=WRITE_FIELDS,
                 python=platform.python_version(),sqlite=sqlite3.sqlite_version,os=platform.platform(),runs={},order=[])
        streams=load(SOURCE)
        with TemporaryDirectory(dir=HERE) as tmp:
            tmp=Path(tmp)
            jobs=[]
            for idx,(repo,items) in enumerate(streams.items()):
                ops,_=prepare(items,"B")
                fence=sum(o[0]=="w" for o in ops)//2
                base=tmp/f"middle-{idx}.sqlite"
                i=0
                with closing(BlockStore(base,"filelist",True)) as db:
                    while db.next_id<fence:
                        if ops[i][0]=="w":
                            assert db.append(*ops[i][1:])
                        i+=1
                    assert db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()==(0,0,0)
                jobs.append((repo,base,ops[i:]))
            for block in range(3):
                order=jobs[block:]+jobs[:block]
                for pos,(repo,base,ops) in enumerate(order):
                    delays=(0,2) if (block+pos)%2==0 else (2,0)
                    for delay in delays:
                        shift=(block+pos+delay//2)%4
                        modes=MODES[shift:]+MODES[:shift]
                        if (block+pos)%2:
                            modes=tuple(reversed(modes))
                        for mode in modes:
                            p=tmp/"trial.sqlite"
                            shutil.copyfile(base,p)
                            key=f"{block}/{delay}/{mode}/{repo}"
                            raw["order"].append(key)
                            raw["runs"][key]=capture(p,ops,mode,delay)
                            p.unlink()
                print("Completed paired block",block+1,flush=True)
        save(archive,raw)
    raw=load(archive)
    assert raw["protocol"]==HASH and raw["source"]==source_hash and len(raw["runs"])==144
    checked=verify_refs(raw)
    result=summarize(raw)
    p=HERE/"results.json"
    if args.verify:
        assert load(p)==result
    else:
        save(p,result)
    print("Verified",checked)


if __name__=="__main__":
    main()
