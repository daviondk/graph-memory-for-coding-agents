"""Interactive, offline SQLite replay of actual CodeNib file rankings and bounded graph updates."""
import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs,urlsplit

HERE=Path(__file__).resolve().parent
PORTABLE=(HERE/"lib").is_dir()
ROUND=HERE.parent
OLD=ROUND.parent/"graph_memory_round63"
DEFAULT="405caf34d52dc85b3655ad2f"


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ranker=load("memory_ranking", HERE/"lib"/"rank.py" if PORTABLE else OLD/"path_control"/"rank.py")
depth=load("rank_depth", HERE/"lib"/"rank_depth.py" if PORTABLE else ROUND/"depth"/"rank_depth.py")
AGE=HERE/"age" if PORTABLE else OLD/"demo"
age=load("age_demo",AGE/"demo.py")


def connect():
    return sqlite3.connect((HERE/"evidence.sqlite").resolve().as_uri()+"?mode=ro",uri=True)


def cases(db):
    return [dict(id=q,repo=repo,kind=kind) for q,repo,kind in db.execute("SELECT q,repo,kind FROM task ORDER BY repo,kind,q")]


def inspect(db,q,mode,revoked,show_gold=False):
    row=db.execute("SELECT repo,base,kind FROM task WHERE q=?",(q,)).fetchone()
    if not row or mode not in ("native","history","path","path_history","guard"):
        raise ValueError("Unknown query or ranking rule")
    repo,base,kind=row
    anchors=[p for p, in db.execute("SELECT path FROM anchor WHERE q=? ORDER BY i",(q,))]
    paths=[p for p, in db.execute("SELECT path FROM candidate WHERE q=? ORDER BY i",(q,))]
    source=db.execute("""SELECT s.a,s.age,s.sha,s.size,c.i FROM slot s
        LEFT JOIN member m ON m.sha=s.sha
        LEFT JOIN candidate c ON c.q=s.q AND c.path=m.path AND NOT EXISTS
        (SELECT 1 FROM anchor a WHERE a.q=s.q AND a.path=c.path)
        WHERE s.q=? ORDER BY s.a,s.age,c.i""",(q,))
    slots={}
    for a,j,sha,n,i in source:
        if (a,j) not in slots:
            slots[a,j]=dict(anchor=anchors[a],age=j,sha=sha,size=n,candidates=[])
        if i is not None:
            slots[a,j]["candidates"].append(i)
    invalid=revoked-{v["sha"] for v in slots.values()}
    if invalid:
        raise ValueError("Retraction outside the stored window")
    events=[[] for _ in anchors]
    for (a,j),v in slots.items():
        if v["sha"] not in revoked:
            events[a].append([v["sha"],v["size"],v["candidates"]])
    orders,_=ranker.build_row(q,dict(paths=paths,anchors=anchors,events=events))
    orders["guard"]=depth.combine(orders["history"],orders["path_history"],{i for i,p in enumerate(paths) if p in anchors})
    order=orders[mode]
    result=dict(id=q,repo=repo,base=base,kind=kind,anchors=anchors,paths=paths,order=order,
                history=orders["history"],events=list(slots.values()),revoked=sorted(revoked))
    if show_gold:
        indices={i for i, in db.execute("SELECT i FROM gold WHERE q=?",(q,))}
        n=db.execute("SELECT n FROM denominator WHERE q=?",(q,)).fetchone()[0]
        result["evaluation"]=dict(gold=sorted(indices),n=n,hits5=len(indices.intersection(order[:5])),
                                  hits10=len(indices.intersection(order[:10])))
    return result


class Server(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send(self,data,kind,code=200):
        self.send_response(code)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        target=urlsplit(self.path)
        args=parse_qs(target.query)
        try:
            if target.path=="/":
                self.send((HERE/"index.html").read_bytes(),"text/html; charset=utf-8")
                return
            if target.path=="/age":
                html=(AGE/"index.html").read_text(encoding="utf-8")
                html=html.replace("<body>",'<body><nav style="padding:0.6em 1em"><a href="/">Back to file retrieval</a></nav>')
                self.send(html.encode(),"text/html; charset=utf-8")
                return
            if target.path=="/api/cases":
                obj=age.cases()
            elif target.path=="/api/state":
                obj=age.evaluate(args["case"][0],int(args["advance"][0]))
            elif target.path=="/cases":
                with closing(connect()) as db:
                    obj=cases(db)
            elif target.path=="/state":
                with closing(connect()) as db:
                    obj=inspect(db,args["case"][0],args.get("mode",["path_history"])[0],
                                set(args.get("revoke",[])),args.get("gold")==["1"])
            else:
                self.send(b"Unknown resource","text/plain",404)
                return
            self.send(json.dumps(obj,separators=(",",":")).encode(),"application/json")
        except (ValueError, KeyError) as error:
            self.send(json.dumps({"error":str(error)}).encode(),"application/json",400)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port",type=int,default=8754)
    args=cli.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",args.port),Server) as server:
        print(f"http://127.0.0.1:{server.server_port}/",flush=True)
        server.serve_forever()
