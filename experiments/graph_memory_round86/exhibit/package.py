"""Build a deterministic offline ZIP and verify a separately extracted copy."""
import argparse
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import ZipFile

from vendor import HERE, fixture, old, runtime


FILES=("README.md","engine.py","serve.py","index.html","style.css","app.js","scenes.json","sessions.json.gz","runtime.zip","snapshot.webp")
NAME="archive-explorer.zip"


def check(body):
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        folder=Path(name)
        with ZipFile(BytesIO(body)) as archive:
            assert set(archive.namelist())==set(FILES)
            archive.extractall(folder)
        command=[sys.executable,"-E","-s","-S","-B","serve.py"]
        subprocess.run(command+["--check"],cwd=folder,check=True)
        proc=subprocess.Popen(command+["--port","0"],cwd=folder,stdout=subprocess.PIPE,text=True)
        try:
            url=proc.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:")
            for path in ("","app.js","style.css"):
                with urlopen(url+path,timeout=10) as r:
                    assert r.status==200 and r.read()
            with urlopen(url+"catalog",timeout=10) as r:
                cat=json.load(r)
                assert len(cat["sessions"])==99 and len(cat["scenes"])==3
            p=cat["scenes"]["context"]
            from urllib.parse import urlencode
            with urlopen(url+"open?"+urlencode(p),timeout=10) as r:
                data=json.load(r)
                assert data["used"]==107 and data["candidate_sizes"]["Standard"]==96
            for query in ("method=unknown","session=missing","step=999999","codec=Rows&codec=Control"):
                try:
                    urlopen(url+"open?"+query,timeout=10).close()
                except HTTPError as err:
                    assert err.code==400
                else:
                    raise ValueError("invalid input accepted")
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    assert runtime()==(HERE/"runtime.zip").read_bytes() and fixture()==(HERE/"sessions.json.gz").read_bytes()
    body=old.build_zip({name:(HERE/name).read_bytes() for name in FILES})
    archive=HERE/NAME
    if args.verify:
        assert archive.read_bytes()==body
    else:
        archive.write_bytes(body)
    check(body)
    print("Verified",len(body),"bytes in the standalone package without site packages.")
