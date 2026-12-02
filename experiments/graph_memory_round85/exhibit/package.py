"""Rebuild the deterministic standalone ZIP and exercise the unpacked stdlib-only service."""
import argparse
from io import BytesIO
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import ZipFile

from vendor import HERE,build_zip,source

NAME="spring-placement-demo.zip"
FILES=("serve.py","engine.py","study-runtime.zip","fixture.json","contrast.json",
       "index.html","style.css","app.js","README.md","snapshot.webp","sketch.webp","memo.webp")


def build():
    if source()!=(HERE/"study-runtime.zip").read_bytes():
        raise ValueError("the distributed runtime diverges from the research code")
    return build_zip({f:(HERE/f).read_bytes() for f in FILES})


def clean_check(body):
    with TemporaryDirectory(dir=HERE,prefix=".review-") as directory:
        with ZipFile(BytesIO(body)) as archive:
            assert set(archive.namelist())==set(FILES)
            archive.extractall(directory)
        command=[sys.executable,"-E","-s","-S","-B","serve.py"]
        subprocess.run(command+["--check"],cwd=directory,check=True)
        process=subprocess.Popen(command+["--port","0"],cwd=directory,stdout=subprocess.PIPE,text=True)
        try:
            base=process.stdout.readline().strip()
            assert base.startswith("http://127.0.0.1:")
            for case,step,plan,value in [("memo",40,"QueryMemo",32),("sketch",47,"InternPool",147),
                                         ("dictionary",70,"PlusBoth",208),("dictionary",70,"InternPool",0),
                                         ("sketch",47,"HybridLRU",0),("dictionary",70,"HybridLRU",0)]:
                url=f"{base}api?case={case}&step={step}&plan={plan}"
                with urlopen(url,timeout=10) as response:
                    obj=json.load(response)
                assert obj["plan"]==plan and obj["selected"]["exchange"]==value
            for path in ("","app.js","style.css"):
                with urlopen(base+path,timeout=10) as response:
                    assert response.status==200 and response.read()
            for path in ("api?case=unknown","api?step=123456","api?plan=X&plan=PlusBoth"):
                try:
                    urlopen(base+path,timeout=10).close()
                except HTTPError as e:
                    assert e.code==400
                else:
                    raise ValueError("invalid input accepted")
        finally:
            process.terminate()
            process.wait(timeout=10)
    print("Clean extracted ZIP passed without site packages; real SQLite controls and invalid requests verified.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    buf=build()
    if args.verify:
        assert buf==(HERE/NAME).read_bytes()
    else:
        (HERE/NAME).write_bytes(buf)
    clean_check(buf)
