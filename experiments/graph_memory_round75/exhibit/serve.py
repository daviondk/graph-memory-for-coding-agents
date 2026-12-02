"""Serve the guided indirect-competitor scene alongside the complete SQLite archive."""
import argparse
from contextlib import closing
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "graph_memory_round73/explain"))
from explain_app import archive, handler as original_handler
from database import get_window,open_read,ranking
from guidance import guidance,parameters


def handler(database):
    class Exhibit(original_handler(database)):
        def do_GET(self):
            address = urlsplit(self.path)
            path = address.path
            if path in ("/case", "/case/"):
                self.answer(200, (HERE/"case.html").read_bytes(), "text/html; charset=utf-8")
            elif path in ("/rivals","/rivals/"):
                self.answer(200, (HERE/"rivals.html").read_bytes(), "text/html; charset=utf-8")
            elif path=="/api/guidance":
                try:
                    p=parameters(address.query)
                    with closing(open_read(database)) as db:
                        w=get_window(db,p["sid"],p["stop"],p["mode"])
                        current=ranking(db,w,p["mask"])
                    result=guidance(w,current,p["file"],p["mask"],p["k"],p["strategy"])
                    status=200
                except ValueError as exc:
                    result,status={"error":str(exc)},400
                except LookupError as exc:
                    result,status={"error":str(exc)},404
                self.answer(status,json.dumps(result,separators=(",",":")).encode(),"application/json; charset=utf-8")
            else:
                super().do_GET()
    return Exhibit


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", type=Path)
    cli.add_argument("--port", type=int, default=8775)
    args = cli.parse_args()
    with archive(args.db) as db, ThreadingHTTPServer(("127.0.0.1", args.port), handler(db)) as http:
        print(f"http://127.0.0.1:{http.server_port}/case?mask=7", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
