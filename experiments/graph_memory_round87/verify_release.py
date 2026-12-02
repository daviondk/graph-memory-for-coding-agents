"""Audit the artifacts and replay the recorded claims from a full checkout."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SHORT = REPO / "docs/progress-report-r87.md"
MANIFEST = HERE / "release_sha256.json"

RESEARCH = (
    "hints/evaluate.py --verify",
    "ranking/study.py --verify",
    "ranking/audit.py",
    "ranking/factorial/ablate.py --verify",
    "ranking/storage/measure.py --verify",
    "ranking/storage/audit.py",
    "ranking/storage/ids/check.py --verify",
    "baselines/compare.py --verify",
    "cross_agent/evaluate.py --verify",
    "planner/evaluate.py --verify",
    "planner/audit.py",
    "official/evaluate.py --verify",
    "official/count.py --verify",
    "official/transport.py --verify",
    "official/sqlite/measure.py --verify",
    "official/sqlite/repeated.py --verify",
    "rank_transfer/evaluate.py --verify",
    "rank_transfer/audit.py",
    "degree/measure.py --verify",
    "degree/audit.py",
)
EXHIBIT = (
    "demo/pack_data.py",
    "demo/audit.py",
    "demo/package.py",
    "demo/browser_check.py",
    "video/walkthrough.py",
    "paper/build.py --verify",
)


def inventory():
    files = [p for p in HERE.rglob("*") if p.is_file() and p!=MANIFEST and
             "__pycache__" not in p.parts and p.suffix not in {".pyc",".pyo"}]
    return {f.relative_to(REPO).as_posix():sha256(f.read_bytes()).hexdigest() for f in sorted(files+[SHORT])}


def check_manifest():
    recorded = json.loads(MANIFEST.read_bytes())
    current = inventory()
    changed = [p for p in sorted(current.keys() | recorded.keys()) if current.get(p)!=recorded.get(p)]
    if changed:
        raise ValueError(f"Different or absent files: {changed}")
    print(f"Verified the SHA-256 digests of {len(recorded)} artifacts",flush=True)


def check_links():
    docs = [*HERE.rglob("*.md"),SHORT]
    for path in docs:
        for target in re.findall(r"\]\(([^)\s]+)\)",path.read_text("utf-8")):
            name = unquote(target.split("#",1)[0])
            if name and "://" not in name and not name.startswith("mailto:") and not (path.parent/name).exists():
                raise FileNotFoundError(f"{path}: {name}")
    print(f"Checked relative links in {len(docs)} documents",flush=True)


def run(line):
    rel,*opts=line.split()
    script=HERE/rel
    proc=subprocess.run([sys.executable,"-B",str(script),*opts],cwd=script.parent,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    if proc.returncode:
        raise RuntimeError(f"{line} failed ({proc.returncode})\n"+proc.stdout.decode("utf-8",errors="replace")[-3500:])
    return line


def verify(jobs):
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for cmd in pool.map(run,RESEARCH):
            print("Passed "+cmd,flush=True)
    for cmd in EXHIBIT:
        print("Passed "+run(cmd),flush=True)
    print(f"Passed all {len(RESEARCH)+len(EXHIBIT)} experiment and delivery checks",flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument("--full",action="store_true",help="verify artifact hashes, links and all replay checks")
    mode.add_argument("--replay",action="store_true",help="run the experiment checks without sealing")
    mode.add_argument("--seal",action="store_true",help="create the release manifest once")
    cli.add_argument("--jobs",choices=(1,2,3),type=int,default=2)
    args=cli.parse_args()
    if not __debug__:
        cli.error("run without -O")
    if args.seal:
        with MANIFEST.open("x",encoding="utf-8",newline="\n") as f:
            f.write(json.dumps(inventory(),indent=2,sort_keys=True)+"\n")
    if not args.replay:
        check_manifest()
        check_links()
    if args.full or args.replay:
        verify(args.jobs)
    if args.full:
        check_manifest()
