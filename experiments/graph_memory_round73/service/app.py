"""Offline HTTP UI and command-line entry points for the source-withdrawal database."""
from argparse import ArgumentParser
from contextlib import closing,contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
from urllib.parse import parse_qs,urlsplit
from database import HERE,catalog,create,get_window,open_read,solve


@contextmanager
def archive(path):
    if path:
        yield Path(path)
    else:
        with tempfile.TemporaryDirectory(dir=HERE,prefix=".archive-") as directory:
            p=Path(directory)/"memory.sqlite"
            create(p)
            yield p


def handler(database):
    class Service(BaseHTTPRequestHandler):
        def answer(self,status,data,mime):
            self.send_response(status)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.end_headers();self.wfile.write(data)

        def do_GET(self):
            address=urlsplit(self.path)
            p=address.path
            if p=="/":
                self.answer(200,(HERE/"index.html").read_bytes(),"text/html; charset=utf-8");return
            def output(status,value):
                self.answer(status,json.dumps(value,separators=(",",":")).encode(),"application/json; charset=utf-8")
            if p not in ("/api/catalog","/api/window","/api/query"):
                output(404,dict(error="Unknown endpoint"));return
            try:
                args=parse_qs(address.query,keep_blank_values=True)
                def arg(key,fallback=None):
                    v=args.get(key,[fallback])
                    if len(v)!=1 or v[0] is None:raise ValueError("Missing or repeated parameter: "+key)
                    return v[0]
                with closing(open_read(database)) as db:
                    if p=="/api/catalog":
                        payload=catalog(db)
                    else:
                        w=get_window(db,int(arg("sid")),int(arg("stop")),arg("mode","independent"))
                        payload=w if p=="/api/window" else solve(db,w,arg("file"),int(arg("mask",w["full"])))
                output(200,payload)
            except ValueError as exc:
                output(400,dict(error=str(exc)))
            except LookupError as exc:
                output(404,dict(error=str(exc)))
    return Service


def main():
    parser=ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    b=sub.add_parser("build");b.add_argument("database",type=Path)
    server=sub.add_parser("serve");server.add_argument("--db",type=Path);server.add_argument("--port",default=8765,type=int)
    lookup=sub.add_parser("query");lookup.add_argument("--db",type=Path)
    for k in ("sid","stop","file"):lookup.add_argument("--"+k,required=True,type=int)
    lookup.add_argument("--mode",choices=("independent","grouped"),default="independent");lookup.add_argument("--mask",type=int)
    args=parser.parse_args()
    if args.cmd=="build":
        create(args.database);print(args.database.resolve());return
    with archive(args.db) as path:
        if args.cmd=="query":
            with closing(open_read(path)) as db:
                w=get_window(db,args.sid,args.stop,args.mode)
                print(json.dumps(solve(db,w,args.file,args.mask if args.mask is not None else w["full"]),indent=2))
        else:
            with closing(open_read(path)) as db: count=catalog(db)["stats"]
            with ThreadingHTTPServer(("127.0.0.1",args.port),handler(path)) as http:
                print(f"http://127.0.0.1:{http.server_port}/  ({count['session']} sessions)",flush=True)
                try:http.serve_forever()
                except KeyboardInterrupt:pass


if __name__=="__main__":
    main()
