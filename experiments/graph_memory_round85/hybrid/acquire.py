"""Optionally reconstruct the next two recorded Cursor runs from pinned public Parquet."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"transfer"))
import archive85 as archive
import prepare_transfer as source
from transfer_io import anon, read, require, slug


def save(name,value,verify):
    path=HERE/name
    body=(json.dumps(value,separators=(",",":"),sort_keys=True)+"\n").encode()
    if verify:
        require(json.loads(body)==read(path),name)
    else:
        with path.open("xb") as f:
            f.write(gzip.compress(body,mtime=0))


def catalogue(verify):
    original=read(HERE.parent/"transfer/catalog.json.gz")
    rows=archive.catalog(original["spring"],archive.META)
    cursor=[(i,j,r) for i,shard in enumerate(rows) for j,r in enumerate(shard)
            if r["scaffold"]=="cursor" and r["model"]=="composer-2.5"]
    runs=sorted({r["run_index"] for _,_,r in cursor if r["run_index"]>max(original["runs"])})[:2]
    old_repos={slug(repo) for repo,_ in original["july_pairs"]}
    selected={}
    for i,j,r in cursor:
        if r["run_index"] not in runs:
            continue
        sid=anon("trace",r["trajectory_id"])
        assert sid not in selected and sid not in original["selected"]
        name=slug(r["repo"])
        selected[sid]=dict(shard=i,row=j,repo=r["repo"],project=anon("project",name),
                           task=anon("task",r["instance_id"]),run=r["run_index"],prior_project=name in old_repos)
    assert len({(v["run"],v["task"]) for v in selected.values()})==len(selected)
    save("catalog.json.gz",dict(revision=archive.REV,spring=original["spring"],runs=runs,selected=selected),verify)
    print("Selected runs",runs,"sessions",len(selected),flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect",action="store_true")
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if args.collect==args.verify or not __debug__:
        cli.error("choose --collect or --verify, run without -O")
    catalogue(args.verify)
    # The source parser resolves its input and output directory at call time.
    source.HERE=HERE
    source.save=save
    source.prepare(args.verify)
    print("Input statuses",Counter(v["status"] for v in read(HERE/"ledger.json.gz").values()))
