"""Check the inventory or reproduce the archived R84 results and both demos."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
MANIFEST = HERE / "release_sha256.json"
LINKED = [REPO / "docs/progress-report-r84.md"]
REPLAYS = [
    ("actions/verify.py",),
    ("benchmark/verify.py",),
    ("codec/snapshot.py", "--verify"),
    ("codec/grade.py", "--verify"),
    ("codec_check/check.py", "--verify"),
    ("theory/check.py", "--verify"),
    ("renaming/study.py", "--verify"),
    ("index/verify.py", "--verify"),
    ("shared/independent.py",),
    ("shared/forecast_shared.py", "--verify"),
    ("shared/grade_shared.py", "--verify"),
    ("shared/history/freeze_history.py", "--verify"),
    ("shared/history/grade_history.py", "--verify"),
    ("history/verify.py",),
    ("general/verify.py",),
    ("reader/verify.py", "--verify"),
    ("exhibit/check.py", "--browser"),
    ("history_view/serve.py", "--archive"),
    ("history_view/front_smoke.py", "--channel", "msedge"),
    ("video/record.py", "--verify"),
    ("package/build.py", "--verify"),
    ("paper/build.py", "--verify"),
]


def inventory():
    files = [p for p in HERE.rglob("*") if p.is_file() and p != MANIFEST
             and "__pycache__" not in p.parts and p.suffix not in {".pyc", ".pyo"}]
    return {p.relative_to(REPO).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in sorted(files + LINKED)}


def verify():
    expected = json.loads(MANIFEST.read_bytes())
    current = inventory()
    changed = [p for p in sorted(current.keys() | expected.keys()) if current.get(p) != expected.get(p)]
    if changed:
        raise ValueError(f"Missing, changed or unexpected release files: {changed}")
    print(f"Verified {len(expected)} paths against SHA-256 inventory", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--full", action="store_true", help="also replay the experiments and verify delivered files")
    mode.add_argument("--manifest", action="store_true", help="create the inventory once before release")
    mode.add_argument("--verify", action="store_true", help="verify the inventory (default)")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O so numerical assertions are checked")
    if args.manifest:
        content = json.dumps(inventory(), indent=2, sort_keys=True) + "\n"
        with MANIFEST.open("x", encoding="utf-8", newline="\n") as out:
            out.write(content)
    verify()
    if args.full:
        for script, *options in REPLAYS:
            print("Verifying", script, *options, flush=True)
            entry = HERE / script
            subprocess.run([sys.executable, "-B", str(entry), *options], cwd=entry.parent, check=True)
        verify()
        print(f"Passed all {len(REPLAYS)} archived replays and artifact checks", flush=True)


if __name__ == "__main__":
    main()
