"""Audit the recorded measurement without re-running a timer."""
import argparse
import hashlib
from pathlib import Path

from analyze import HERE,compute,load
from link_model import derived


def sha(path):
    data=path.read_text(encoding="utf-8-sig").encode() if path.suffix==".json" else path.read_bytes()
    return hashlib.sha256(data).hexdigest()


def source_digest(path):
    return hashlib.sha256(path.read_text(encoding="utf-8-sig").encode()).hexdigest()


def verify(folder,metadata_only):
    receipt=load(folder/"checksums.json")
    for f,expected in receipt.items():
        assert sha(folder/f)==expected,f
    env=load(folder/"environment.json")
    assert env["affinity"]==[0] and 0 in env["available"] and not env["gc_enabled"]
    assert env["perf_counter"]["monotonic"] and env["process_cpu_sec"]>0 and env["elapsed_sec"]>0
    assert env["end_utc"]>env["start_utc"]
    for name,value in env["implementation_hashes"].items():
        assert source_digest(HERE/name)==value,name
    assert compute(folder)==load(folder/"results.json")
    assert derived(folder)==load(folder/"link_model.json")
    if not metadata_only:
        from reference import load_tasks
        tasks,catalog=load_tasks()
        assert len(tasks)==228 and catalog==load(folder/"catalog.json.gz")
    print("Verified raw intervals, all method-order permutations, project intervals and recorded hashes."
          + ("" if metadata_only else " Rebuilt every causal answer, routed SELECT and returned BLOB from R84."))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,default=HERE)
    cli.add_argument("--timings-only",action="store_true",help="Verify the timing ledger without the R84 source archive.")
    args=cli.parse_args()
    verify(args.out,args.timings_only)


