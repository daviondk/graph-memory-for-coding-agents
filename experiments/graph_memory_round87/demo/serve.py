"""Run the Agent Memory Replay exhibit locally with the Python standard library."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from urllib.parse import parse_qs, urlsplit

from engine import HERE, actual, catalog, corpus, view


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parts = urlsplit(self.path)
        try:
            if parts.path == "/":
                payload, kind = (HERE / "index.html").read_bytes(), "text/html; charset=utf-8"
            else:
                q = parse_qs(parts.query)
                if parts.path == "/api/sessions":
                    value = catalog()
                elif parts.path in {"/api/rank","/api/reveal"}:
                    sid, step = q["session"][0], int(q["step"][0])
                    session = corpus()["sessions"][sid]
                    if not 0 <= step < len(session["search"]):
                        raise ValueError("search outside session")
                    value = (view(sid,step,q["method"][0]) if parts.path == "/api/rank"
                             else {"actual":actual(session,step)})
                else:
                    self.send_error(404)
                    return
                payload, kind = json.dumps(value, allow_nan=False).encode(), "application/json"
        except (ValueError, KeyError, IndexError):
            self.send_error(400, "Invalid session, step or method")
            return
        self.send_response(200)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(payload)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port",type=int,default=8757)
    args=cli.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
        print(f"Open http://127.0.0.1:{server.server_port}/ (Ctrl+C to stop)",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
