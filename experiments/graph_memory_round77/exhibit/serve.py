"""A local read-only SQLite visitor exhibit for conditional minimum-cost rank explanations."""
import argparse
from contextlib import closing
from functools import lru_cache
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs,urlsplit

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round75/exhibit"))
from importlib.util import module_from_spec,spec_from_file_location
spec=spec_from_file_location("r75_exhibit",EXP/"graph_memory_round75/exhibit/serve.py")
previous=module_from_spec(spec)
spec.loader.exec_module(previous)
previous_handler,archive=previous.handler,previous.archive
from database import get_window,open_read,ranking
sys.path.insert(0,str(HERE.parent/"point/sparse"))
from sparse_world import SparseWorld,engine

# Configure the frozen R76 point solver once, for this standalone server process.
engine.World=SparseWorld
CASE=("2","e1a6223c78d567836dba",10,"independent",14)


def solve(events,fixed,groups,target,keep):
    remaining=[j for j in range(len(groups)) if not keep>>j&1]
    pinned=fixed | sum(group for j,group in enumerate(groups) if keep>>j&1)
    result=engine.solve(events,pinned,[groups[j] for j in remaining],target,"dijkstra_late")
    if result is None:return None
    cost,length,mask=result
    removed=sum(1<<j for i,j in enumerate(remaining) if mask>>i&1)
    return dict(cost=cost,length=length,removed=removed)


def api(path):
    @lru_cache(maxsize=32)
    def prepare(sid,stop,mode,target):
        with closing(open_read(path)) as db:
            if sid==0:
                run,token,_,_,_=CASE
                sid=db.execute("SELECT id FROM session WHERE run=? AND token=?",(run,token)).fetchone()[0]
            w=get_window(db,sid,stop,mode)
            initial=ranking(db,w,w["full"])
        if str(target) not in w["names"]:raise ValueError("File is outside this window")
        events=[(e["width"],list(map(int,e["files"]))) for e in w["events"]]
        fixed,*groups=w["masks"]
        base=solve(events,fixed,groups,target,0)
        return w,events,fixed,groups,base,next(r["rank"] for r in initial if int(r["file"])==target)

    def reply(sid,stop,mode,target,keep):
        w,events,fixed,groups,base,original=prepare(sid,stop,mode,target)
        if keep<0 or keep & ~(base["removed"] if base else 0):
            raise ValueError("Choose only groups in the initial minimum-cost explanation")
        answer=solve(events,fixed,groups,target,keep) if keep else base
        top=[]
        if answer is not None:
            dropped=sum(g for j,g in enumerate(groups) if answer["removed"]>>j&1)
            with closing(open_read(path)) as db:top=ranking(db,w,w["full"]^dropped)[:3]
            assert len(top)>=2 and int(top[1]["file"])==target
        detail=[]
        for j,g in enumerate(groups):
            members=[i for i in range(len(events)) if g>>i&1]
            detail.append(dict(group=j+1,source_events=[w["start"]+i for i in members],
                               mentions=sum(len(events[i][1]) for i in members)))
        return dict(sid=w["sid"],stop=stop,mode=mode,target=str(target),alias=w["names"][str(target)],
                    original_rank=original,base=base,keep=keep,answer=answer,top=top,groups=detail)
    return reply


def handler(path):
    reply=api(path)
    class Exhibit(previous_handler(path)):
        def do_GET(self):
            address=urlsplit(self.path)
            if address.path in ("/pins","/pins/","/cost"):
                file=HERE/"index.html" if address.path!="/cost" else EXP/"graph_memory_round76/scale/demo/index.html"
                self.answer(200,file.read_bytes(),"text/html; charset=utf-8")
                return
            if address.path!="/api/pins":
                super().do_GET()
                return
            try:
                query=parse_qs(address.query,keep_blank_values=True)
                def param(k,default):
                    values=query.get(k,[default])
                    if len(values)!=1:raise ValueError("Repeated parameter: "+k)
                    return values[0]
                data=reply(int(param("sid",0)),int(param("stop",CASE[2])),param("mode",CASE[3]),
                           int(param("file",CASE[4])),int(param("keep",0)))
                status=200
            except (ValueError,LookupError,OverflowError) as e:
                status=400
                data=dict(error=str(e))
            self.answer(status,json.dumps(data,separators=(",",":")).encode(),"application/json; charset=utf-8")
    return Exhibit


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db",type=Path)
    cli.add_argument("--port",type=int,default=8777)
    args=cli.parse_args()
    with archive(args.db) as path,ThreadingHTTPServer(("127.0.0.1",args.port),handler(path)) as service:
        print(f"http://127.0.0.1:{service.server_port}/pins",flush=True)
        try:service.serve_forever()
        except KeyboardInterrupt:pass
