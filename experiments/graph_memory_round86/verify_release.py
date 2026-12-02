"""Reproduce the archived measurements, exact answers and public demo from a full checkout."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
MANIFEST = HERE / "release_sha256.json"
REPORT = REPO / "docs/progress-report-r86.md"
CHECKS = [
    "budget/sweep.py --verify",
    "external/evaluate.py --verify",
    "codec/study.py --verify",
    "codec/bloom/replay.py --verify",
    "codec/per_source/study_rows.py --verify",
    "codec/per_source/study_rows.py --verify --transfer",
    "demand/study.py --verify",
    "demand/audit.py",
    "demand/confirmation/confirm.py --verify",
    "demand/confirmation/audit.py",
    "adaptive_read/predict.py --verify",
    "adaptive_read/audit.py",
    "adaptive_read/visibility.py",
    "adaptive_read/correction/correct.py --verify",
    "adaptive_read/correction/audit.py",
    "clock_storage/replay.py --verify",
    "pushdown/study.py --verify",
    "pushdown/study.py --verify --external",
    "pushdown/ablation/check.py --verify",
    "timing/measure.py --tcp-verify",
    "link/measure_link.py --verify",
    "sideinfo/evaluate.py --verify",
    "sideinfo/transfer/test_transfer.py --verify",
    "sideinfo/standard/benchmark.py --verify",
    "sideinfo/standard/benchmark.py --verify --transfer",
]
for script in ("edges/replay.py", "aliases/measure.py", "sideinfo/lazy/replay.py"):
    CHECKS.extend(f"{script} --verify --run {run}" for run in (2, 3, 4))
DEMO_CHECKS = [
    "exhibit/vendor.py --verify",
    "exhibit/fixtures.py --verify",
    "exhibit/serve.py --check",
    "exhibit/verify_panel.py",
    "exhibit/package.py --verify",
    "exhibit/browser_check.py",
    "video/walkthrough.py --verify",
    "paper/build.py --verify",
]


def inventory():
    files = [p for p in HERE.rglob("*") if p.is_file() and p != MANIFEST
             and "__pycache__" not in p.parts and p.suffix not in {".pyc", ".pyo"}]
    return {p.relative_to(REPO).as_posix(): sha256(p.read_bytes()).hexdigest() for p in sorted(files + [REPORT])}


def check_manifest():
    recorded = json.loads(MANIFEST.read_bytes())
    actual = inventory()
    changed = [p for p in sorted(actual.keys() | recorded.keys()) if actual.get(p) != recorded.get(p)]
    if changed:
        raise ValueError(f"Missing, modified or unexpected files: {changed}")
    print(f"Verified the SHA-256 digests of {len(actual)} files", flush=True)


def run(line):
    filename, *options = line.split()
    script = HERE / filename
    result = subprocess.run([sys.executable, "-B", str(script), *options], cwd=script.parent,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f"{line} failed ({result.returncode}):\n"
                           + result.stdout.decode("utf-8", errors="replace")[-3500:])
    return line


def verify_results(jobs):
    # Replays are deterministic, except that new sockets and browsers test the live delivery path.
    # Measured clock samples themselves are checked against recorded frames, timings and schedule.
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for line in pool.map(run, CHECKS):
            print("Passed " + line, flush=True)
    for line in DEMO_CHECKS:
        print("Passed " + run(line), flush=True)
    print(f"Passed all {len(CHECKS) + len(DEMO_CHECKS)} experiment and delivery checks", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--full", action="store_true", help="verify hashes and replay the recorded claims")
    mode.add_argument("--replay", action="store_true", help="run the checks without requiring a manifest")
    mode.add_argument("--seal", action="store_true", help="create the release manifest once")
    parser.add_argument("--jobs", choices=(1, 2, 3), type=int, default=2)
    args = parser.parse_args()
    if not __debug__:
        parser.error("start without -O; the timing verifier controls its worker configuration")
    if args.seal:
        with MANIFEST.open("x", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(inventory(), indent=2, sort_keys=True) + "\n")
    if not args.replay:
        check_manifest()
    if args.replay or args.full:
        verify_results(args.jobs)
    if args.full:
        check_manifest()


if __name__ == "__main__":
    main()
