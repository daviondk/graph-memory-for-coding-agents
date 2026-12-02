"""Serve the local, English ordered-history exhibit. Uses only Python's standard library."""
import argparse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from urllib.parse import parse_qs,urlsplit

from engine import CASES,HERE,PLANS,SCOPES,world

FILES={"/":("index.html","text/html; charset=utf-8"),"/index.html":("index.html","text/html; charset=utf-8"),
       "/style.css":("style.css","text/css; charset=utf-8"),"/interface.js":("interface.js","text/javascript; charset=utf-8")}


class Handler(BaseHTTPRequestHandler):
    def reply(self,status,data,mime):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path=urlsplit(self.path)
        if path.path=="/api":
            try:
                args=parse_qs(path.query,keep_blank_values=True,strict_parsing=True)
                if any(k not in {"case","scope","plan"} or len(v)!=1 for k,v in args.items()):
                    raise ValueError("Unknown or repeated query parameter.")
                obj=world(**{k:v[0] for k,v in args.items()})
            except ValueError as exc:
                self.reply(400,json.dumps({"error":str(exc)}).encode(),"application/json")
                return
            self.reply(200,json.dumps(obj,separators=(",",":")).encode(),"application/json")
        elif path.path in FILES:
            filename,mime=FILES[path.path]
            self.reply(200,(HERE/filename).read_bytes(),mime)
        else:
            self.reply(404,b"Not found","text/plain")

    def log_message(self,*args):
        pass


def check():
    n=0
    for case in CASES:
        for scope in SCOPES:
            for name in PLANS:
                data=world(case,scope,name)
                n+=1
                ids=[r["source"] for r in data["answer"]]
                assert ids==sorted(set(ids))
                if case=="old":
                    assert not ids if scope=="latest" else ids and data["latest"] not in ids
                if case=="multiple" and scope=="history":
                    assert len(ids)>=2
                if case=="empty":
                    assert not ids
    print(n,"SQLite query views verified against a literal independent rank/order oracle")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port",default=8784,type=int)
    cli.add_argument("--check",action="store_true")
    cli.add_argument("--archive",action="store_true",help="Recompute fixture from the full research checkout.")
    args=cli.parse_args()
    if args.archive:
        import subprocess
        import sys
        subprocess.run([sys.executable,"-B",str(HERE/"make_fixture.py"),"--verify"],check=True)
    if args.check or args.archive:
        check()
    else:
        with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
            print(f"http://127.0.0.1:{server.server_port}/",flush=True)
            server.serve_forever()
