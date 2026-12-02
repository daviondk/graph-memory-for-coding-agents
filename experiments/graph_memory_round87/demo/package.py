"""Build a deterministic standalone ZIP and exercise the real server from its extracted files."""
import argparse
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen
import zipfile

HERE=Path(__file__).resolve().parent
ZIP=HERE/"agent-memory-replay.zip"
FILES=("README.md","engine.py","index.html","serve.py","sessions.json.gz")


def archive():
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        for name in FILES:
            entry=zipfile.ZipInfo(name,(1980,1,1,0,0,0))
            entry.compress_type=zipfile.ZIP_DEFLATED
            entry.external_attr=0o644 << 16
            z.writestr(entry,(HERE/name).read_bytes())
    return buf.getvalue()


def launch():
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        with zipfile.ZipFile(ZIP) as z:
            assert tuple(z.namelist())==FILES and z.testzip() is None
            z.extractall(tmp)
        proc=subprocess.Popen([sys.executable,"-S","-B","serve.py","--port","0"],cwd=tmp,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        try:
            line=proc.stdout.readline()
            assert line.startswith("Open http://127.0.0.1:"),line
            base=line.split()[1]
            def get(endpoint):
                with urlopen(base+endpoint,timeout=10) as resp:
                    return resp.read()
            assert len(json.loads(get("api/sessions")))==436
            query="session=246a7e6cf1699e52362a&step=4&method=Flat"
            assert json.loads(get("api/rank?"+query))["recommendation"][2]["file"]==15
            assert json.loads(get("api/reveal?"+query))["actual"]==15
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect",action="store_true")
    args=cli.parse_args()
    buf=archive()
    if args.collect:
        with ZIP.open("xb") as f: f.write(buf)
    assert ZIP.read_bytes()==buf
    launch()
    print("Verified",len(buf),"ZIP bytes and a standard-library server launched from the extracted archive.")
