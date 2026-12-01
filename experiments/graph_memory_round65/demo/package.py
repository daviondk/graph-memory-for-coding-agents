"""Generate and smoke-test the independently extractable offline demonstration."""
import argparse
from io import BytesIO
import json
from pathlib import Path
import tempfile
import subprocess
import sys
from urllib.request import urlopen
import zipfile

HERE=Path(__file__).resolve().parent
FILES=("START.txt","serve.py","index.html","evidence.sqlite","navigation.html")
ARCHIVE=HERE/"first-read-memory.zip"

def archive():
    data=BytesIO()
    with zipfile.ZipFile(data,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for name in FILES:
            entry=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));entry.compress_type=zipfile.ZIP_DEFLATED
            entry.external_attr=0o644<<16
            source = HERE.parent / "combined" / "demo" / name if name == "navigation.html" else HERE / name
            z.writestr(entry,source.read_bytes(),compresslevel=9)
    return data.getvalue()

def smoke():
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".bundle-") as work:
        dest=Path(work)
        with zipfile.ZipFile(ARCHIVE) as z:
            assert tuple(z.namelist())==FILES and z.testzip() is None
            z.extractall(dest)
        process=subprocess.Popen([sys.executable,"-B",str(dest/"serve.py"),"--port","0"],cwd=dest,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            line=process.stdout.readline()
            assert line.startswith("Open http://127.0.0.1:"),line
            address=line.split()[1]
            with urlopen(address+"api/issues",timeout=10) as res:assert len(json.load(res))==87
            with urlopen(address+"api/replay?q=Mongoose%2F19&gold=1",timeout=10) as res:
                assert json.load(res)["evaluation"]["targets"][0]["rank"]==3
            with urlopen(address,timeout=10) as res:assert b"First-read memory" in res.read()
            with urlopen(address+"navigation",timeout=10) as res:
                assert res.status == 200 and b"<html" in res.read().lower()
        finally:
            process.terminate();process.communicate(timeout=10)

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    content=archive()
    if args.verify:assert content==ARCHIVE.read_bytes()
    else:ARCHIVE.write_bytes(content)
    smoke()
    print(len(content),"bytes; extracted standalone bundle served 87 issues")
