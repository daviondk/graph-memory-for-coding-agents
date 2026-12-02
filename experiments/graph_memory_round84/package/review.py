"""Start or verify the two bundled SQLite exhibits using only the Python standard library."""
import argparse
from contextlib import contextmanager, ExitStack
from hashlib import sha256
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
from queue import Queue,Empty
import re
import subprocess
import sys
import threading
from urllib.request import urlopen
import webbrowser

HOME=Path(__file__).resolve().parent
ROUND=HOME/"experiments/graph_memory_round84"
BOOT = """import runpy, sys
from pathlib import Path
script = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(script.parent))
sys.argv = [str(script), '--port', '0']
runpy.run_path(str(script), run_name='__main__')
"""


def integrity():
    manifest=json.loads((HOME/"INCLUDE.json").read_text(encoding="utf-8"))
    for name,spec in manifest["files"].items():
        file=(HOME/name).resolve()
        if not file.is_relative_to(HOME):
            raise ValueError(f"Unexpected manifest path: {name}")
        data=file.read_bytes()
        if len(data)!=spec["bytes"] or sha256(data).hexdigest()!=spec["sha256"]:
            raise ValueError(f"Missing or changed package file: {name}")
    return len(manifest["files"])


@contextmanager
def viewer(folder):
    script=ROUND/folder/"serve.py"
    # Isolated Python deliberately ignores PYTHONPATH, user packages and site initialization.
    args=[sys.executable,"-I","-S","-B","-u","-c",BOOT,str(script)]
    proc=subprocess.Popen(args,cwd=HOME,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8")
    first=Queue()
    try:
        threading.Thread(target=lambda:first.put(proc.stdout.readline()),daemon=True).start()
        try:
            line=first.get(timeout=15).strip()
        except Empty:
            raise RuntimeError(f"Viewer did not start: {folder}") from None
        match=re.search(r"http://127\.0\.0\.1:(\d+)/",line)
        if not match or not int(match.group(1)):
            raise RuntimeError(f"Viewer startup failed: {folder}: {line}")
        yield match.group(0)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        proc.stdout.close()


def landing(urls):
    return f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ordered provenance · Reviewer exhibits</title><style>
body{{max-width:740px;margin:10vh auto;padding:0 24px;color:#183034;background:#f4f3ee;font:18px/1.5 system-ui,sans-serif}}
h1{{line-height:1.04;font-size:clamp(34px,6vw,55px);letter-spacing:-.05em}}a{{color:#165b41;font-weight:650}}
section{{padding:14px 0;border-top:1px solid #adbdb4}}section p{{margin:6px 0}}</style>
<h1>Ordered provenance</h1><p>Explore two live SQLite exhibits with anonymized Cursor traces.</p>
<section><a href="{urls[0]}">Can this query skip SQLite?</a><p>Compare four 26-byte sketches of one
five-file search. Try the observed miss and inspect the SQL receipts.</p></section>
<section><a href="{urls[1]}">Which earlier searches found this file?</a><p>Switch from the latest
search to whole history and inspect each matching source in order.</p></section>""".encode()


def portal(urls,port):
    payload=landing(urls)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path!="/":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Length",str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        def log_message(self,*args):
            pass
    return ThreadingHTTPServer(("127.0.0.1",port),Handler)


def check(urls,gate):
    def get(url):
        with urlopen(url,timeout=10) as f:
            return f.read()
    html=get(gate).decode()
    for u in urls:
        assert f'href="{u}"' in html
        assert b"<html" in get(u).lower()
    for u,js in zip(urls,("app.js","interface.js")):
        assert get(u+"style.css") and get(u+js)
    first,history=urls
    cases=0
    for fixture in ("archive","collision"):
        for probe in ("hit","miss","false"):
            d=json.loads(get(first+f"api?source={fixture}&probe={probe}"))
            assert d["source"]==fixture and d["probe"]==probe
            assert d["adaptive_steps"][-1]["bits"]==(8 if fixture=="archive" else 5)
            assert [r["sql"] for r in d["methods"]]==([1,0,0,0] if probe=="miss" else [1]*4)
            assert [r["payload_bytes"] for r in d["methods"]]==([1,1,1,6] if probe=="hit" else [0]*4)
            assert all(r["answer"]==(d["words"] if probe=="hit" else []) for r in d["methods"])
            cases+=1
    assert json.loads(get(first+"api?source=archive&q=fffffffffffff"))["query"]=="fffffffffffff"
    expected={"old":[0],"multiple":[0,1],"empty":[]}
    for case in expected:
        for scope in ("latest","history"):
            for plan in ("Fused","UniformParts","Adaptive","PlusByte"):
                d=json.loads(get(history+f"api?case={case}&scope={scope}&plan={plan}"))
                ids=[r["source"] for r in d["answer"]]
                assert ids==(expected[case] if scope=="history" else [s for s in expected[case] if s==d["latest"]])
                for r in d["answer"]:
                    assert d["file_id"] in r["ids"] and len(r["ids"])==r["width"]==len(r["files"])
                if scope=="history":
                    b={r["name"]:r["blob_bytes"] for r in d["plans"]}
                    assert [b[n] for n in ("Fused","UniformParts","Adaptive","PlusByte")]==(
                        {"old":[72,42,72,41],"multiple":[144,84,144,82],"empty":[0,0,0,0]}[case])
                cases+=1
    print(f"Verified the landing page, both UIs, four assets, one custom query and {cases} live SQLite views.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check",action="store_true",help="verify the manifest and live local SQL scenarios, then exit")
    cli.add_argument("--open",action="store_true",help="open the landing page in the default browser")
    cli.add_argument("--port",default=0,type=int,help="landing-page port; by default the OS chooses a free port")
    args=cli.parse_args()
    if not __debug__ or args.port<0 or args.port>65535:
        cli.error("use normal Python and a valid port")
    n=integrity()
    with ExitStack() as stack:
        urls=[stack.enter_context(viewer(f)) for f in ("exhibit","history_view")]
        gate=stack.enter_context(portal(urls,args.port))
        url=f"http://127.0.0.1:{gate.server_port}/"
        if args.check:
            t=threading.Thread(target=gate.serve_forever,daemon=True)
            t.start()
            try:
                check(urls,url)
                print(f"Validated SHA-256 on all {n} declared payloads.")
            finally:
                gate.shutdown()
                t.join()
        else:
            print(f"Open {url} in a browser. Stop both exhibits with Ctrl+C.",flush=True)
            if args.open:
                webbrowser.open(url)
            try:
                gate.serve_forever()
            except KeyboardInterrupt:
                pass

