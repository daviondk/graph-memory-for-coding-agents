"""Serve the guided indirect-competitor scene alongside the complete SQLite archive."""
import argparse
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "graph_memory_round73/explain"))
from explain_app import archive, handler as original_handler


def handler(database):
    class Exhibit(original_handler(database)):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path in ("/case", "/case/"):
                self.answer(200, (HERE/"case.html").read_bytes(), "text/html; charset=utf-8")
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
