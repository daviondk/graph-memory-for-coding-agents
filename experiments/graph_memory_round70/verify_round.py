"""Verify the R70 artifact inventory, evidence receipts and optional experimental replays."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("archive_inventory", HERE.parent / "graph_memory_round66/verify_round.py")
archive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)
archive.HERE = HERE
archive.MANIFEST = HERE / "artifact-digests.json"
rec = archive.record


def crosscheck():
    data = rec("necessary/results.json")
    assert (data["search"]["swe"]["guaranteed"], data["search"]["swe"]["possible"]) == (457, 920)
    assert (data["reads"]["mixed"]["sure_hit"], data["reads"]["mixed"]["conditional_hit"]) == (9, 12)
    example = data["observed_simple_failure"]
    assert (example["mandatory"], example["low"], example["high"], example["file"]) == (3, 3, 8, 1)
    ordered = rec("order/results.json")["totals"]
    assert ordered["mixed"]["guaranteed_frozen_only"] == 4 and ordered["swe-agent"].get("orders_changed", 0) == 0
    assert sum(row["legalReplays"] for row in rec("demo/enumeration.json").values()) == 148767
    wal = rec("live/results.json")["swe/8"]
    assert wal["events"] == 283 and wal["full_per_run"] + wal["point_per_run"] == 2264
    assert rec("fastwrite/audit.json")["swe"]["counts"]["saved_predecessor_visits"] == 5437
    wide = rec("scale/results.json")["repeated-swe"]
    plans = [wide[key] for key in ("raw", "tagged", "answers_raw")]
    assert len({plan["raw_sha256"] for plan in plans}) == 1
    assert [plan["events"] for plan in plans] == [100000] * 3
    assert [plan["sqlite_bytes"] for plan in plans] == [2732032, 2736128, 4481024]
    b = rec("benchmark/results.json")
    assert [b["lite"]["metrics"][m]["hit1"] for m in ("positive", "unsigned", "base", "reader")] == [58, 60, 65, 75]
    f = rec("focus/bounded.json")
    assert f["exhaustive_prefix_queries"] == 80838
    assert sum(r["forecasts"] for panel in f["by_panel"].values() for r in panel.values()) == 4017
    projected = rec("projected/logical.json")
    assert sum(panel["counts"]["mask_pairs"] for panel in projected.values()) == 95892
    for panel in rec("projected/packed-results.json").values():
        assert panel["build"]["tagged"]["bytes"] == panel["build"]["raw"]["bytes"]
    assert rec("bounded_states/results.json")["larger_universes"][0]["exact_bits"] == 34
    suite = rec("solver/sensitivity.json")
    assert [suite["totals"][s]["full"] for s in ("conditional", "next", "static", "original")] == [20, 20, 20, 0]
    assert rec("solver/results.json")["physical_calls"] == 37
    for folder, seal in (("solver", "decision-seal"), ("focus", "prediction-seal"), ("focus", "result-seal"),
                         ("benchmark", "prediction-seal"), ("benchmark", "result-seal"), ("projected", "seal")):
        for name, digest in rec(f"{folder}/{seal}.json").items():
            assert archive.digest(HERE / folder / name) == digest, (folder, name)
    dispatch = rec("dispatch/seal.json")
    for key, directory in (("files", "dispatch"), ("previous", "projected")):
        for name, digest in dispatch[key].items():
            assert archive.digest(HERE / directory / name) == digest, (directory, name)
    for name, digest in rec("solver/input-seal.json")["files"].items():
        assert archive.digest(HERE / "solver" / name) == digest, name
    paper = rec("manuscript/verification.json")
    assert len(paper["pages"]) == 4 and paper["paper_sha256"] == archive.digest(HERE / "manuscript/paper.pdf")
    for name, digest in paper["input_sha256"].items():
        assert archive.digest(HERE / name) == digest, name
    video = rec("demo_video/verification.json")
    assert video["decoded_full_file"] and video["html_sha256"] == archive.digest(HERE / "demo/pinned-reachability.html")
    for name, field in (("walkthrough.mp4", "file_sha256"), ("captions.srt", "captions_sha256")):
        assert archive.digest(HERE / "demo_video" / name) == video[field]


CHECKS = [
    "pinned/evaluate.py --verify", "pinned/audit.py --verify", "pinned/bench.py --verify",
    "boundary/study.py --verify", "boundary/examples.py --verify", "necessary/evaluate.py --verify",
    "order/compare.py --verify", "resilience/measure.py --verify", "resilience/audit.py --verify",
    "live/measure.py --verify", "live/audit.py --verify",
    "fastwrite/bench.py --verify", "fastwrite/audit.py --verify", "scale/bench.py --verify",
    "benchmark/predict.py", "benchmark/grade.py", "benchmark/audit.py", "benchmark/specificity.py",
    "benchmark/test_extraction.py", "focus/forecast.py", "focus/evaluate.py", "focus/audit_focus.py",
    "focus/bounded.py", "bounded_states/states.py --verify", "projected/run.py --check", "projected/compact_control.py --check",
    "transfer_order/evaluate.py --verify", "transfer_order/check.py --verify",
    "dispatch/bench.py --check", "dispatch/check_times.py", "dispatch/export_endpoints.py --check",
    "demo/build.py --verify", "demo/check.js --verify",
    "solver/audit70.py --verify", "manuscript/verify.py --verify",
]
SOLVER = ["solver/grade70.py --verify", "solver/audit70.py --score --verify",
          "solver/calibrate70.py --verify", "solver/sensitivity70.py --verify"]
MEDIA = ["demo/check_ui.py --verify", "demo_video/record_demo.py --verify", "manuscript/verify.py --verify --render"]


def replay(commands):
    for command in commands:
        script, *flags = command.split()
        path = HERE / script
        runtime = ["node"] if path.suffix == ".js" else [sys.executable, "-B", "-X", "utf8"]
        result = subprocess.run([*runtime, path.name, *flags], cwd=path.parent, capture_output=True,
                                encoding="utf-8", errors="replace")
        if result.returncode:
            raise RuntimeError(f"{command}\n{result.stderr}\n{result.stdout}")
        print("PASS", command, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal", action="store_true", help="Seal all staged round artifacts")
    parser.add_argument("--replay", action="store_true", help="Recompute from archived experimental inputs")
    parser.add_argument("--solver", action="store_true", help="Run the archived edits against pinned author tests")
    parser.add_argument("--media", action="store_true", help="Render the paper, test the UI and decode the video")
    args = parser.parse_args()
    crosscheck()
    if args.replay:
        replay(CHECKS)
    if args.solver:
        replay(SOLVER)
    if args.media:
        replay(MEDIA)
    crosscheck()
    if args.seal:
        names = archive.inventory()
        assert "REPORT_RU.md" in names and "manuscript/paper.pdf" in names
        archive.verify_links(names)
        marks = {name: archive.digest(HERE / name) for name in names}
        archive.MANIFEST.write_bytes((json.dumps(marks, indent=2, sort_keys=True) + "\n").encode())
    else:
        marks = rec(archive.MANIFEST.name)
        assert all(archive.digest(HERE / name) == digest for name, digest in marks.items())
        if (HERE.parents[1] / ".git").exists():
            assert sorted(marks) == archive.inventory()
        archive.verify_links(marks)
    print(f"Verified {len(marks)} archived artifacts.")


if __name__ == "__main__":
    main()
