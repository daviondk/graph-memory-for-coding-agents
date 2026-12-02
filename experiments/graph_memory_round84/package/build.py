"""Build the reviewer ZIP or verify and execute a fresh, isolated extraction."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED,ZipFile,ZipInfo

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[2]
ZIPNAME="ordered-provenance-review.zip"
R83="experiments/graph_memory_round83"
R84="experiments/graph_memory_round84"
FILES={
    "review.py":HERE/"review.py",
    "README.md":HERE/"REVIEWER.md",
    f"{R83}/exhibit/source.json":REPO/R83/"exhibit/source.json",
    **{f"{R84}/{folder}/{file}":REPO/R84/folder/file
       for folder,names in (
           ("exhibit",("engine.py","serve.py","index.html","app.js","style.css")),
           ("history_view",("engine.py","serve.py","fixture.json","index.html","interface.js","style.css")),
           ("codec",("tagcodec.py",)),("history",("plans.py",)),("general",("wide.py",)))
       for file in names}}


def encode(obj):
    return (json.dumps(obj,indent=2,sort_keys=True,ensure_ascii=True)+"\n").encode()


def digest(raw):
    return sha256(raw).hexdigest()


def members():
    contents={name:path.read_bytes() for name,path in FILES.items()}
    manifest={"format":1,"self":"INCLUDE.json","self_digest_location":"ZIP end-of-central-directory comment",
              "files":{name:{"bytes":len(raw),"sha256":digest(raw)} for name,raw in contents.items()}}
    contents["INCLUDE.json"]=encode(manifest)
    return contents


def comment(manifest):
    return ("SHA-256 INCLUDE.json "+digest(manifest)).encode()


def make():
    outputs=[HERE/ZIPNAME,HERE/"INCLUDE.json",HERE/"bundle.json"]
    if any(p.exists() for p in outputs):
        raise FileExistsError("Build outputs already exist; use --verify for the published ZIP")
    contents=members()
    buf=BytesIO()
    with ZipFile(buf,"w") as archive:
        for name,raw in sorted(contents.items()):
            info=ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.compress_type=ZIP_DEFLATED
            info.create_system=3
            info.external_attr=0o100644<<16
            archive.writestr(info,raw,compresslevel=9)
        archive.comment=comment(contents["INCLUDE.json"])
    packed=buf.getvalue()
    assert len(packed)<2_000_000
    receipt={"archive":ZIPNAME,"bytes":len(packed),"sha256":digest(packed),
             "members":len(contents),"uncompressed_bytes":sum(map(len,contents.values())),
             "manifest_sha256":digest(contents["INCLUDE.json"])}
    for dest,val in zip(outputs,(packed,contents["INCLUDE.json"],encode(receipt)),strict=True):
        with dest.open("xb") as f:
            f.write(val)


def verify():
    receipt=json.loads((HERE/"bundle.json").read_text(encoding="utf-8"))
    path=HERE/ZIPNAME
    packed=path.read_bytes()
    assert receipt["archive"]==ZIPNAME and len(packed)==receipt["bytes"]<2_000_000
    assert receipt["sha256"]==digest(packed)
    expected=members()
    manifest=expected["INCLUDE.json"]
    assert receipt["manifest_sha256"]==digest(manifest) and (HERE/"INCLUDE.json").read_bytes()==manifest
    assert receipt["uncompressed_bytes"]==sum(map(len,expected.values()))
    with tempfile.TemporaryDirectory() as work:
        root=Path(work).resolve()
        target=root/"unpacked"
        external=root/"empty-working-directory"
        target.mkdir()
        external.mkdir()
        assert not target.is_relative_to(REPO) and not list(target.iterdir()) and not list(external.iterdir())
        with ZipFile(BytesIO(packed)) as z:
            names=z.namelist()
            assert sorted(names)==sorted(expected) and receipt["members"]==len(names)
            assert z.comment==comment(manifest) and z.testzip() is None
            # The exact allow-list above excludes path traversal, links and extra files.
            for info in z.infolist():
                assert info.external_attr>>16==0o100644 and z.read(info)==expected[info.filename]
            z.extractall(target)
        env={k:v for k,v in os.environ.items() if k.upper() not in ("PYTHONPATH","PYTHONHOME","VIRTUAL_ENV")}
        subprocess.run([sys.executable,"-I","-S","-B",str(target/"review.py"),"--check"],
                       cwd=external,env=env,check=True,timeout=60)
    print(f"{receipt['members']} exact ZIP members; {len(packed)} bytes; SHA-256 {receipt['sha256']}")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--build",action="store_true")
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if not __debug__ or args.verify==args.build:
        cli.error("choose --build or --verify, without -O")
    if args.build:
        make()
    verify()

