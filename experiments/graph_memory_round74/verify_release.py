"""Verify the compact reports, or replay all source-dependent checks from a local benchmark."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "artifact-digests.json"
LOCAL = [
    "fusion/predict.py", "fusion/random_control.py", "retention/audit_counts.py",
    "retention/score.py", "holdout/score.py", "holdout/audit.py", "official/audit.py",
    "vibe_history/measure.py", "vibe_history/audit.py", "vibe_history/audit/fixtures.py",
    "rank_controls/study.py predict", "rank_controls/study.py score",
]


def inventory():
    raw = subprocess.check_output(["git", "ls-files", "-z", "--", "."], cwd=HERE)
    return sorted(f.decode() for f in raw.split(b"\0") if f and f.decode() != MANIFEST.name)


def files_and_links(sealing):
    if sealing:
        names = inventory()
        assert "REPORT_RU.md" in names and "official/results.json" in names
        hashes = {f: sha256((HERE / f).read_bytes()).hexdigest() for f in names}
        MANIFEST.write_bytes((json.dumps(hashes, indent=2, sort_keys=True) + "\n").encode())
    hashes = json.loads(MANIFEST.read_bytes())
    for name, expected in hashes.items():
        path = HERE / name
        assert sha256(path.read_bytes()).hexdigest() == expected, name
        if path.suffix == ".md":
            for dest in re.findall(r"\[[^\]\n]*\]\(([^()\s]+)\)", path.read_text("utf-8-sig")):
                target = unquote(dest.split("#")[0])
                if target and "://" not in target and not target.startswith("mailto:"):
                    assert (path.parent / target).exists(), (name, target)
    if (HERE.parents[1] / ".git").exists():
        assert sorted(hashes) == inventory()
    return len(hashes)


def run(interpreter, spec, env, extra=()):
    rel, *options = spec.split()
    script = HERE / rel
    process = subprocess.run([interpreter, "-B", "-X", "utf8", script.name, *options, *extra, "--verify"],
                             cwd=script.parent, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if process.returncode:
        raise RuntimeError(f"{spec}\n" + process.stdout.decode("utf8", "replace")[-3500:])
    print("PASS", spec, flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--seal", action="store_true")
    cli.add_argument("--sources", action="store_true", help="Repeat the upstream-history and official-label checks too")
    cli.add_argument("--home", type=Path, default=Path(os.environ.get("VIBE_BENCH_HOME", "D:/CodexResearch/x20-official-vibe/VibeMemBench")))
    cli.add_argument("--arrow-python", default=sys.executable, help="Python with PyArrow for the frozen card extractor")
    args = cli.parse_args()
    n = files_and_links(args.seal)
    env = dict(os.environ, VIBE_BENCH_HOME=str(args.home), VIBE_BENCHMARK=str(args.home / "benchmark"))
    calls = [(sys.executable, spec, []) for spec in LOCAL]
    if args.sources:
        calls.append((args.arrow_python, "fusion/predict.py --rebuild", []))
        calls.append((sys.executable, "fusion/score.py", ["--home", str(args.home)]))
        for spec in ("retention/replay.py", "holdout/run.py", "official/predict.py", "official/score.py"):
            calls.append((sys.executable, spec, ["--base", str(args.home)]))
        for spec in ("vibe_history/measure.py --sources", "vibe_history/schema.py", "vibe_history/audit/inventory.py",
                     "vibe_history/audit/small_screen.py", "vibe_history/audit/v1_cases.py", "vibe_history/audit/replay.py",
                     "vibe_history/audit/test_receipts.py", "vibe_history/audit/chain_witness.py"):
            calls.append((sys.executable, spec, []))
    for interpreter, spec, options in calls:
        run(interpreter, spec, env, options)
    assert files_and_links(False) == n
    print(f"Verified {n} files and {len(calls)} replay commands.")


if __name__ == "__main__":
    main()
