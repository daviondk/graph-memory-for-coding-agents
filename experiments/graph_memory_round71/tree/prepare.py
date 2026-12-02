"""Pin public fixture; only emit state links, booleans and anonymous file/rank pairs."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

HERE=Path(__file__).resolve().parent
REV="f61d0cac4e5f33b61ef37d5d59fd2916563f04c0"
URI=f"https://raw.githubusercontent.com/a-antoniades/swe-search/{REV}/tests/traj.json"
DIGEST="a36efeba858cd3fb95b9085b8a3affb2bbd4e088c845813d5b613e5ab35659e8"


def verify_mode():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true",help="Compare the calculated output with the released file.")
    return cli.parse_args().verify


def save(path,data,verify=False):
    if path.suffix==".gz":
        body=json.dumps(data,sort_keys=True,separators=(",",":")).encode()
        raw=gzip.compress(body,mtime=0)
    else:
        raw=(json.dumps(data,sort_keys=True,indent=2)+"\n").encode()
    if verify:
        assert path.read_bytes()==raw, path.name
    else:
        path.write_bytes(raw)


def main():
    with urlopen(URI,timeout=12) as res:
        data=res.read(1079002)
    assert hashlib.sha256(data).hexdigest()==DIGEST
    obj=json.loads(data)
    states=obj["transitions"]
    names=set()
    spans={}
    for s in states:
        authoritative=(s.get("properties") or {}).get("ranked_spans",[])
        spans[s["id"]]=[(row["rank"],row["file_path"]) for row in authoritative
                         if isinstance(row,dict) and isinstance(row.get("rank"),(float,int))
                         and isinstance(row.get("file_path"),str) and row["file_path"]]
        names.update(path for _,path in spans[s["id"]])
    keys=sorted(names,key=lambda p:hashlib.sha256(("R71-tree|"+p).encode()).digest())
    pseudonym={p:i for i,p in enumerate(keys,1)}
    sanitized=[dict(id=s["id"],parent=s.get("previous_state_id"),state=s["name"],
                    has_timestamp=bool(s.get("timestamp")),has_checkpoint=bool((s.get("snapshot") or {}).get("repository",{}).get("commit")),
                    explicit_spans=[[rank,pseudonym[path]] for rank,path in spans[s["id"]]]) for s in states]
    assert len({r["id"] for r in sanitized})==len(sanitized)
    save(HERE/"projection.json.gz",dict(revision=REV,source_sha256=DIGEST,uri=URI,bytes=len(data),states=sanitized),verify_mode())


if __name__=="__main__":
    main()
