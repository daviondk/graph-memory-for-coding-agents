"""Hash-select complete unseen traces inside the registered payload budget."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
R68=HERE.parents[1]/"graph_memory_round68/transfer_plan"
sys.path.insert(0,str(R68))
from mimo_fetch import NAME, PIN, fetch

CATEGORIES=("code_generation","data_processing","refactoring","debugging","algorithms")


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def collect(work):
    prior=json.loads(gzip.decompress((R68/"mimo/ledger.json.gz").read_bytes()))
    excluded={r[0] for r in prior}
    eligible=[]
    for cat in CATEGORIES:
        rows=json.loads(fetch(f"https://huggingface.co/api/datasets/{NAME}/tree/{PIN}/session/{cat}?limit=500",524288))
        for r in rows:
            if r["type"]=="file" and r["path"].endswith(".jsonl") and r["size"]<=768*1024:
                key=digest(r["path"])
                if key not in excluded:
                    eligible.append((key,r))
    selected=[]
    size=0
    for key,r in sorted(eligible):
        if size+r["size"]<=8*1024*1024:
            selected.append((key,r))
            size+=r["size"]
    assert (len(eligible),len(selected),size)==(668,272,8386276)
    work.mkdir(parents=True,exist_ok=True)

    def one(pair):
        key,row=pair
        path=work/(key+".jsonl")
        n=row["size"]
        data=path.read_bytes() if path.exists() else fetch(f"https://huggingface.co/datasets/{NAME}/resolve/{PIN}/"+row["path"],n)
        assert len(data)==n
        if "lfs" in row:
            assert hashlib.sha256(data).hexdigest()==row["lfs"]["oid"]
        else:
            assert hashlib.sha1(f"blob {n}\0".encode()+data).hexdigest()==row["oid"]
        if not path.exists():
            path.write_bytes(data)
        return [key,row["path"].split("/")[1],n,hashlib.sha256(data).hexdigest()]

    with ThreadPoolExecutor(max_workers=5) as pool:
        result=list(pool.map(one,selected))
    (work/"verified.json").write_text(json.dumps(result),encoding="utf-8")
    return len(result),size


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work",type=Path)
    print(collect(cli.parse_args().work))
