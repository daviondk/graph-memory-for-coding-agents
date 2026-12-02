"""Check the R83 inventory and optionally replay every experiment from archived inputs.

A full replay uses Python with NumPy, bundled SQLite and the committed projections
in rounds 71, 82 and 83. It does not collect new timings or start a language model.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
MANIFEST = HERE / "release_sha256.json"
LINKED = [REPO / "docs/progress-report-r83.md"]

REPLAYS = [
    ("expiry/freeze.py", "--verify"),
    ("expiry/bench.py", "--verify"),
    ("expiry/anonymous/check.py", "--verify"),
    ("provenance/routing.py", "train", "--verify"),
    ("provenance/routing.py", "predict", "--verify"),
    ("provenance/cursor_reads.py", "--verify"),
    ("provenance/evaluate.py", "--verify"),
    ("provenance/evaluate.py", "--timing", "--verify"),
    ("behavior/predict.py", "--verify"),
    ("behavior/grade.py", "--verify"),
    ("behavior/control/forecast_control.py", "--verify"),
    ("behavior/control/grade_control.py", "--verify"),
    ("benchmark/verify.py",),
    ("benchmark/budget/verify.py",),
    ("codec_theory/check.py", "--verify"),
    ("codec/forecast.py", "--verify"),
    ("codec/grade.py", "--verify"),
    ("codec/native_full.py", "--verify"),
    ("codec/position_scan/study.py", "--verify"),
    ("exhibit/check.py", "--archive"),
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
    changed = [p for p in sorted(current.keys() | expected.keys())
               if current.get(p) != expected.get(p)]
    if changed:
        raise ValueError(f"Missing, changed or unexpected release files: {changed}")
    print(f"Verified {len(expected)} paths against SHA-256 inventory", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--full", action="store_true", help="also rerun the released checks")
    mode.add_argument("--manifest", action="store_true", help="create the inventory for this release")
    mode.add_argument("--verify", action="store_true", help="verify the inventory (default)")
    args = parser.parse_args()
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
        print(f"Passed all {len(REPLAYS)} archived replays", flush=True)


if __name__ == "__main__":
    main()
