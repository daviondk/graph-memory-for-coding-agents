"""Open the self-contained spring placement exhibit on localhost."""
import argparse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from urllib.parse import parse_qs,urlsplit

from engine import CASES,HERE, PLANS, fixture, replay, world

FILES = {"/":("index.html","text/html; charset=utf-8"),"/style.css":("style.css","text/css; charset=utf-8"),
         "/app.js":("app.js","text/javascript; charset=utf-8")}


class Handler(BaseHTTPRequestHandler):
    def reply(self,status,data,mime):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        uri=urlsplit(self.path)
        if uri.path=="/api":
            try:
                options=parse_qs(uri.query,keep_blank_values=True,strict_parsing=True)
                if any(k not in {"step","plan","case"} or len(v)!=1 for k,v in options.items()):
                    raise ValueError("Unknown or repeated parameter")
                step=int(options["step"][0]) if "step" in options else None
                data=world(step,options.get("plan",["PlusBoth"])[0],options.get("case",["memo"])[0])
            except ValueError as exc:
                self.reply(400,json.dumps({"error":str(exc)}).encode(),"application/json")
                return
            self.reply(200,json.dumps(data,separators=(",",":")).encode(),"application/json")
        elif uri.path in FILES:
            name,mime=FILES[uri.path]
            self.reply(200,(HERE/name).read_bytes(),mime)
        else:
            self.reply(404,b"Not found","text/plain")

    def log_message(self,*args):
        pass


def check():
    if not __debug__:
        raise RuntimeError("Run without -O so the study's oracle assertions remain enabled.")
    for case in ("memo","dictionary"):
        check_case(case)


def check_case(case):
    data=fixture(case)
    events=replay(data["records"])
    assert sum(len(e["answer"]) for e in events)==data["study_answers"]
    for plan in PLANS:
        results=[world(e["step"],plan,case) for e in events]
        views=[r["selected"] for r in results]
        actual=dict(sql=sum(v["selects"] for v in views),rows=sum(len(v["returned"]) for v in views),
                    blob=sum(v["blob"] for v in views),exchange=sum(v["exchange"] for v in views))
        assert actual==data["study_totals"][plan],plan
        assert all(r["selected"]["before"]["bytes"]<=r["cap"] for r in results)
    print(len(events)*len(PLANS),"observed Read x policy views; all answers and session receipts verified.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port",default=8785,type=int)
    cli.add_argument("--check",action="store_true")
    args=cli.parse_args()
    if args.check:
        check()
    else:
        with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
            print(f"http://127.0.0.1:{server.server_port}/",flush=True)
            server.serve_forever()
