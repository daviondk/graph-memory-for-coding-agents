"""Assemble the independent two-screen demonstration from pinned original assets and the new navigation replay."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen
import zipfile

HERE=Path(__file__).resolve().parent
OLD=HERE.parents[1]/"graph_memory_round65/demo/first-read-memory.zip"
PIN="2a74636059a451239e4cd0a0687ca703fb477217eff79938d014535736c9e0cc"
ARCHIVE=HERE/"first-read-memory.zip"
NAMES=("START.txt","serve.py","index.html","evidence.sqlite","navigation.html")


def contents():
    old=OLD.read_bytes()
    assert sha256(old).hexdigest()==PIN
    result=BytesIO()
    with zipfile.ZipFile(BytesIO(old)) as source,zipfile.ZipFile(result,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as target:
        assert tuple(source.namelist())==NAMES
        for name in NAMES:
            data=(HERE/"navigation.html").read_bytes() if name=="navigation.html" else source.read(name)
            if name=="START.txt":
                data+=b"\nOn the navigation screen, choose the earlier or held-out issue panel. Compare search since the last file change, retained search, observed imports and a rank-matched placebo. Reveal the observed next open after inspecting the forecast.\n"
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            info.external_attr=0o644<<16
            target.writestr(info,data,compresslevel=9)
    return result.getvalue()


@contextmanager
def serve_extracted():
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".bundle-") as work:
        dest=Path(work)
        with zipfile.ZipFile(ARCHIVE) as z:
            assert tuple(z.namelist())==NAMES and z.testzip() is None
            z.extractall(dest)
        proc=subprocess.Popen([sys.executable,"-I","-B","serve.py","--port","0"],cwd=dest,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            line=proc.stdout.readline()
            assert line.startswith("Open http://127.0.0.1:"),line
            yield line.split()[1]
        finally:
            proc.terminate()
            proc.communicate(timeout=10)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    payload=contents()
    if args.verify:
        assert ARCHIVE.read_bytes()==payload
    else:
        ARCHIVE.write_bytes(payload)
    with serve_extracted() as base:
        with urlopen(base+"api/issues",timeout=10) as res:
            assert len(json.load(res))==87
        with urlopen(base+"navigation",timeout=10) as res:
            assert res.read()==(HERE/"navigation.html").read_bytes()
    print(len(payload),"bytes",sha256(payload).hexdigest())
