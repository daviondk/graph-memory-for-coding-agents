"""Serve the local interactive exhibit. No external files or network services are requested."""
import argparse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from urllib.parse import parse_qs,urlsplit

from engine import HERE, state


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send(self,status,mime,body):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path)
        paths = {"/":("index.html","text/html; charset=utf-8"),"/app.js":("app.js","text/javascript; charset=utf-8"),
                 "/style.css":("style.css","text/css; charset=utf-8")}
        if path.path in paths:
            name,mime=paths[path.path]
            self.send(200,mime,(HERE/name).read_bytes())
            return
        if path.path!="/api":
            self.send(404,"text/plain",b"Not found")
            return
        try:
            args=parse_qs(path.query,keep_blank_values=True,strict_parsing=True)
            if set(args)-{"source","probe","q"} or any(len(v)!=1 for v in args.values()):
                raise ValueError("Unexpected or duplicate parameter.")
            if "q" in args and "probe" in args:
                raise ValueError("Choose one preset or a custom query.")
            result=state(args.get("source",["archive"])[0],args.get("probe",["hit"])[0],args.get("q",[None])[0])
            self.send(200,"application/json",json.dumps(result).encode())
        except ValueError as exc:
            self.send(400,"application/json",json.dumps({"error":str(exc)}).encode())


def server(port):
    return ThreadingHTTPServer(("127.0.0.1",port),Handler)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port",default=8840,type=int)
    args=cli.parse_args()
    with server(args.port) as http:
        print(f"Open http://127.0.0.1:{http.server_port}/",flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass

