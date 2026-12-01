"""Run the offline first-read replay. Standard-library Python, immutable SQLite, loopback only."""
import argparse
from collections import Counter
from contextlib import closing
from fractions import Fraction
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs,urlsplit

HERE=Path(__file__).resolve().parent
MODES=("native","direct","direct_history","history","fixed_direct","fixed_direct_history")

def connection():
    return sqlite3.connect((HERE/"evidence.sqlite").resolve().as_uri()+"?mode=ro&immutable=1",uri=True)

def tasks(db):
    return [dict(id=q,repo=repo,issue=num) for q,repo,num in db.execute("SELECT id,repo,issue FROM task ORDER BY repo,issue,id")]

def scores(db,q,native,active,mode):
    if mode not in MODES:raise ValueError("Unknown ranking policy")
    first=native[0];weights={}
    if active and "history" in mode:
        marks=",".join("?" for _ in active)
        sql=f"""SELECT m.file, count(*) FROM slot s JOIN member m ON m.event=s.event
                WHERE s.q=? AND s.anchor IN ({marks}) AND m.file NOT IN ({marks}) AND m.file!=?
                GROUP BY m.file"""
        present=set(native[:20] if mode.startswith("fixed_") else native)
        weights={f:n for f,n in db.execute(sql,(q,*active,*active,first)) if f in present}
    if mode=="native":return native,weights
    stop=20 if mode.startswith("fixed_") else len(native)
    rate=Counter(weights.values()); ranks={};higher=0
    for v,n in sorted(rate.items(),reverse=True):ranks[v]=1+higher;higher+=n
    direct=set(active) if "direct" in mode else set()
    scored=[]
    for i,f in enumerate(native[1:stop],2):
        score=Fraction(1,8+i)
        if f in direct:score+=Fraction(1,9)
        if f in weights:score+=Fraction(1,8+ranks[weights[f]])
        scored.append((f,score))
    return native[:1]+[f for f,s in sorted(scored,key=lambda item:-item[1])]+native[stop:],weights

def inspect(db,q,mode,exclude,reveal):
    task=db.execute("SELECT repo,issue,base,observation,bytes,prefix_hash FROM task WHERE id=?",(q,)).fetchone()
    if not task:raise ValueError("Unknown issue")
    records=list(db.execute("SELECT file.id,file.path FROM candidate JOIN file ON file.id=candidate.file WHERE q=? ORDER BY pos",(q,)))
    names=dict(records);native=list(names);first=native[0]
    dependencies=list(db.execute("SELECT file FROM dependency WHERE q=? ORDER BY ordinal",(q,)))
    anchors=[d[0] for d in dependencies]
    if not exclude.issubset(anchors):raise ValueError("Import outside this issue")
    active=[i for i in anchors if i not in exclude]
    current,weights=scores(db,q,native,active,mode)
    full=scores(db,q,native,anchors,mode)[0] if exclude else current
    positions={f:i for i,f in enumerate(native,1)}
    full_positions={f:i for i,f in enumerate(full,1)}
    dep=[]
    for a in anchors:
        events=[sha for sha, in db.execute("SELECT e.sha FROM slot s JOIN episode e ON e.id=s.event WHERE s.q=? AND s.anchor=? ORDER BY s.age",(q,a))]
        dep.append(dict(id=a,path=names[a],events=events,active=a in active))
    gold={f for f, in db.execute("SELECT file FROM target WHERE q=?",(q,))} if reveal else set()
    data=[]
    for i,f in enumerate(current,1):
        row=dict(path=names[f],rank=i,native=positions[f],full=full_positions[f],weight=weights.get(f,0),direct=f in active)
        if reveal:row["target"]=f in gold
        data.append(row)
    result=dict(q=q,repo=task[0],issue=task[1],base=task[2],status=task[3],bytes=task[4],sha256=task[5],first=names[first],
                mode=mode,imports=dep,order=data,
                delta={key:dict(entered=[names[f] for f in current[:5] if f not in seq[:5]],left=[names[f] for f in seq[:5] if f not in current[:5]]) for key,seq in (("native",native),("full",full))})
    if reveal:result["evaluation"]=dict(gold=len(gold),found=len(set(current[:5])&gold),
                                          targets=[r for r in data if r.get("target")])
    return result

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parts=urlsplit(self.path)
        try:
            if parts.path in ("/", "/navigation", "/navigation.html"):
                if parts.path == "/":
                    page = HERE / "index.html"
                else:
                    page = HERE / "navigation.html"
                    if not page.is_file():
                        page = HERE.parent / "combined" / "demo" / "navigation.html"
                content = page.read_bytes()
                kind="text/html; charset=utf-8"
            else:
                fields=parse_qs(parts.query,max_num_fields=16)
                with closing(connection()) as db:
                    if parts.path=="/api/issues":obj=tasks(db)
                    elif parts.path=="/api/replay":
                        q=fields.get("q",["Mongoose/19"])[0]
                        mode=fields.get("mode",["direct_history"])[0]
                        exclude={int(i) for i in fields.get("off",[]) if i}
                        obj=inspect(db,q,mode,exclude,fields.get("gold")==["1"])
                    else:
                        self.send_error(404);return
                kind="application/json; charset=utf-8"
                content=json.dumps(obj,ensure_ascii=True,separators=(",",":")).encode()
        except ValueError as err:
            self.send_error(400,str(err));return
        self.send_response(200);self.send_header("Content-Type",kind);self.send_header("Content-Length",str(len(content)))
        self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(content)
    def log_message(self,format,*args):pass

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port",default=8766,type=int)
    args=cli.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
        print(f"Open http://127.0.0.1:{server.server_port}/ (Ctrl+C to stop)",flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
