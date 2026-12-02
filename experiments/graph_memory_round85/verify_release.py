"""Check the R85 inventory, then optionally replay archived endpoints, RPC and demo."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
MANIFEST=HERE/"release_sha256.json"
LINKED=[REPO/"docs/progress-report-r85.md"]
REPLAYS=[
    ("admission/replay.py","--verify"),
    ("transfer/verify.py",),
    ("placement/study.py","--verify"),
    ("controls/compare.py","--verify"),
    ("hybrid/replay_hybrid.py","--verify"),
    ("hybrid/check_format.py",),
    ("hybrid/audit/check.py",),
    ("hybrid/audit/cold.py",),
    ("latency/verify.py",),
    ("hybrid_time/bench.py","--verify"),
    ("rpc/rpc.py","--verify"),
    ("rpc/rpc.py","--tcp-verify"),
    ("agent/verify.py","--verify"),
    ("exhibit/serve.py","--check"),
    ("exhibit/make_fixture.py","--verify"),
    ("exhibit/check_production.py",),
    ("exhibit/vendor.py","--verify"),
    ("exhibit/package.py","--verify"),
    ("exhibit/browser_check.py",),
    ("video/walkthrough.py","--verify"),
    ("paper/build.py","--verify"),
]


def inventory():
    files=[p for p in HERE.rglob("*") if p.is_file() and p!=MANIFEST and
           "__pycache__" not in p.parts and p.suffix not in {".pyc",".pyo"}]
    return {f.relative_to(REPO).as_posix():sha256(f.read_bytes()).hexdigest() for f in sorted(files+LINKED)}


def verify():
    expected=json.loads(MANIFEST.read_bytes())
    actual=inventory()
    changed=[k for k in sorted(expected.keys()|actual.keys()) if actual.get(k)!=expected.get(k)]
    if changed:
        raise ValueError(f"Missing, unexpected or modified release material: {changed}")
    print("Verified",len(actual),"SHA-256 hashes",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--full",action="store_true",help="also replay the experiments and verify every deliverable")
    mode.add_argument("--verify",action="store_true",help="check the inventory (default)")
    mode.add_argument("--manifest",action="store_true",help="write a new immutable inventory")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O; the timing verifier controls optimization inside its own replay")
    if args.manifest:
        content=json.dumps(inventory(),indent=2,sort_keys=True)+"\n"
        with MANIFEST.open("x",encoding="utf-8",newline="\n") as f:
            f.write(content)
    verify()
    if args.full:
        for name,*options in REPLAYS:
            entry=HERE/name
            print("Verifying",name,*options,flush=True)
            subprocess.run([sys.executable,"-B",str(entry),*options],cwd=entry.parent,check=True)
        verify()
        print("Passed all",len(REPLAYS),"archived experiment and delivery checks",flush=True)


if __name__=="__main__":
    main()
