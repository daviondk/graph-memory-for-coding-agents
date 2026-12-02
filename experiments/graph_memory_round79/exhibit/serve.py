"""Serve the archived rank-memory operator exhibit on loopback."""
import argparse
from collections import defaultdict
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import permutations
import json
from math import lcm
from pathlib import Path
from random import Random
import sqlite3
from statistics import median
import sys
import time
from urllib.parse import parse_qs, urlsplit

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"cert/relative"))
from comparisons import PLANS
sys.path.insert(0,str(HERE.parent/"cert"))
import study


class Archive:
    def __init__(self):
        jobs,selection=study.load()
        self.sql=sqlite3.connect(":memory:")
        self.sql.executescript("""
          CREATE TABLE event (window TEXT, seq INTEGER, width INTEGER, group_no INTEGER,
                              PRIMARY KEY(window,seq)) WITHOUT ROWID;
          CREATE TABLE mention (window TEXT, seq INTEGER, pos INTEGER, file INTEGER,
                                vote INTEGER, tag INTEGER, PRIMARY KEY(window,seq,pos)) WITHOUT ROWID;
        """)
        self.items={}
        for uid in selection:
            (events,fixed,groups,target),family,task,*_=jobs[uid]
            owner={i:j for j,mask in enumerate(groups) for i in range(len(events)) if (1<<i)&mask}
            total=lcm(*(w for w,_ in events))
            stride=max(len(row) for _,row in events)+1
            paths=sorted({p for _,row in events for p in row})
            self.items[uid]=dict(id=uid,family=family,task=task,groups=len(groups),events=len(events),
                                 target=str(target),paths=[str(p) for p in paths])
            self.sql.executemany("INSERT INTO event VALUES (?,?,?,?)",[(uid,i,w,owner.get(i,-1))
                                 for i,(w,_) in enumerate(events)])
            self.sql.executemany("INSERT INTO mention VALUES (?,?,?,?,?,?)",
                                 [(uid,i,k,p,total//w,(i+1)*stride-k) for i,(w,row) in enumerate(events)
                                  for k,p in enumerate(row)])
        self.sql.commit()
        self.sql.execute("PRAGMA query_only=ON")
        self.default=next(k for k,v in self.items.items() if v["family"]=="claude" and 3<=v["groups"]<=7)

    def compare(self,uid,batch,raw_file,world):
        item=self.items[uid]
        if batch not in ("single","all") or world<0 or world>=1<<item["groups"]:
            raise ValueError("Invalid batch or group mask")
        if raw_file not in item["paths"]:
            raise ValueError("Unknown file")
        paths=[int(raw_file)] if batch=="single" else list(map(int,item["paths"]))
        start=time.perf_counter_ns()
        rows=self.sql.execute("""SELECT e.seq,e.width,e.group_no,m.file FROM event e JOIN mention m
               ON e.window=m.window AND e.seq=m.seq WHERE e.window=? ORDER BY e.seq,m.pos""",(uid,)).fetchall()
        ev=[]
        groups=[0]*item["groups"]
        fixed=0
        for seq,width,group,p in rows:
            if len(ev)==seq:
                ev.append((width,[]))
                if group<0:fixed|=1<<seq
                else:groups[group]|=1<<seq
            ev[seq][1].append(p)
        case=ev,fixed,groups,int(raw_file)
        ingest_ns=time.perf_counter_ns()-start
        start=time.perf_counter_ns()
        top=self.sql.execute("""SELECT m.file,SUM(m.vote) AS score,MAX(m.tag) AS recent
            FROM event e JOIN mention m ON e.window=m.window AND e.seq=m.seq
            WHERE e.window=? AND (e.group_no<0 OR ((1<<e.group_no)&?)!=0)
            GROUP BY m.file ORDER BY score DESC, recent DESC LIMIT 2""",(uid,world)).fetchall()
        rank_ns=time.perf_counter_ns()-start
        orders=list(permutations(PLANS))
        Random(790515).shuffle(orders)
        times=defaultdict(list)
        hash_by_plan={}
        reference=None
        for order in orders:
            for name in order:
                start=time.perf_counter_ns()
                value=PLANS[name](case,paths)
                times[name].append(time.perf_counter_ns()-start)
                if reference is None:reference=value
                if reference!=value:raise AssertionError("Unequal rank maps")
                if name not in hash_by_plan:
                    packed=json.dumps([[str(p),format(value[p],"x")] for p in paths],separators=(",",":"))
                    hash_by_plan[name]=sha256(packed.encode("ascii")).hexdigest()
        runner=top[1][0] if len(top)>1 else None
        if any(bool(bits & (1<<world))!=(p==runner) for p,bits in reference.items()):
            raise AssertionError("Physical plan disagrees with live SQL rank")
        return dict(id=uid,world=world,worlds=1<<len(groups),batch=batch,target=raw_file,
                    plans={k:dict(ns=times[k],median_us=median(times[k])/1000,digest=hash_by_plan[k]) for k in PLANS},
                    files=[dict(id=str(p),worlds=reference[p].bit_count(),second=bool(reference[p]&(1<<world))) for p in paths],
                    sql=dict(read_us=ingest_ns/1000,rank_us=rank_ns/1000,rows=len(rows),
                             top=[dict(id=str(p),score=s,latest=t) for p,s,t in top]))


def serve(port):
    archive=Archive()
    page=(HERE/"index.html").read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def send_value(self,code,value,content="application/json; charset=utf-8"):
            raw=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=True).encode()
            self.send_response(code)
            self.send_header("Content-Type",content)
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            path=urlsplit(self.path)
            if path.path=="/":self.send_value(200,page,"text/html; charset=utf-8")
            elif path.path=="/api/catalog":self.send_value(200,dict(default=archive.default,windows=list(archive.items.values())))
            elif path.path=="/api/compare":
                try:
                    args={k:v[0] for k,v in parse_qs(path.query).items()}
                    item=archive.items[args["id"]]
                    value=archive.compare(item["id"],args.get("batch","single"),args.get("target",item["target"]),
                                          int(args.get("world",(1<<item["groups"])-1)))
                except (KeyError,ValueError) as e:
                    self.send_value(400,dict(error=str(e)))
                    return
                self.send_value(200,value)
            else:self.send_value(404,dict(error="Unknown route"))

        def log_message(self,*args):pass

    with HTTPServer(("127.0.0.1",port),Handler) as server:
        print("http://127.0.0.1:"+str(server.server_port),flush=True)
        try:server.serve_forever()
        finally:archive.sql.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port",default=8779,type=int)
    serve(cli.parse_args().port)
