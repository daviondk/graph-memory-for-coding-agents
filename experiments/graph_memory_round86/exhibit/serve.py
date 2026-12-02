"""Run the offline, read-only search-provenance exhibit on localhost."""
import argparse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from urllib.parse import parse_qs,urlsplit
from engine import CODECS,HERE,METHODS,PREDICATES,menu,world


class Handler(BaseHTTPRequestHandler):
    def send(self,status,data,mime):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(data)

    def json(self,status,data):
        self.send(status,json.dumps(data,separators=(",",":")).encode(),"application/json")

    def do_GET(self):
        uri=urlsplit(self.path)
        if uri.path=="/catalog":
            self.json(200,{"sessions":menu(),"scenes":json.loads((HERE/"scenes.json").read_bytes()),
                           "methods":METHODS,"predicates":PREDICATES,"codecs":CODECS})
        elif uri.path=="/open":
            try:
                params=parse_qs(uri.query,keep_blank_values=True,strict_parsing=True)
                if set(params)-{"session","step","budget","method","predicate","codec"} or any(len(v)!=1 for v in params.values()):
                    raise ValueError("Invalid or repeated parameter")
                opts={k:v[0] for k,v in params.items()}
                sid=opts.get("session",menu()[0]["id"])
                data=world(sid,int(opts["step"]) if "step" in opts else None,int(opts.get("budget",32)),
                           opts.get("method","InternPool"),opts.get("predicate","Pushdown"),opts.get("codec","Rows"))
            except ValueError as exc:
                self.json(400,{"error":str(exc)})
                return
            self.json(200,data)
        elif uri.path in ("/","/app.js","/style.css"):
            name,mime={"/":("index.html","text/html; charset=utf-8"),"/app.js":("app.js","text/javascript"),
                       "/style.css":("style.css","text/css")}[uri.path]
            self.send(200,(HERE/name).read_bytes(),mime)
        else:
            self.send(404,b"Not found","text/plain")

    def log_message(self,*args):
        pass


def smoke():
    scenes=json.loads((HERE/"scenes.json").read_bytes())
    for name,p in scenes.items():
        w=world(p["session"],p["step"],p["budget"],p["method"],p["predicate"],p["codec"])
        assert w["answer"] and w["used"]==len(bytes.fromhex(w["request"]+w["response"]))
        if name=="filter":
            old=world(p["session"],p["step"],32,"InternPool","Global","Rows")
            assert w["used"]<old["used"] and w["answer"]==old["answer"]
        if name=="eviction":
            alt=world(p["session"],p["step"],32,"InternPool","Pushdown","Rows")
            assert not w["sql"] and alt["sql"] and w["answer"]==alt["answer"]
        if name=="context":
            assert w["anchors"] and w["candidate_sizes"]["Shared"]<w["candidate_sizes"]["Control"]
    print(len(menu()),"real sessions; every guided case recomputed with SQLite.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check",action="store_true")
    cli.add_argument("--port",default=8786,type=int)
    args=cli.parse_args()
    if not __debug__:
        cli.error("run without -O to keep the archived research checks enabled")
    if args.check:
        smoke()
    else:
        with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
            print(f"http://127.0.0.1:{server.server_port}/",flush=True)
            server.serve_forever()
