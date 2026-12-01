"""Check the tracked archive, links and numerical agreements across independent studies."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "artifact-digests.json"


def record(name):
    data = (HERE / name).read_bytes()
    if name.endswith(".gz"):
        data = gzip.decompress(data)
    return json.loads(data)


def digest(name):
    return sha256((HERE / name).read_bytes()).hexdigest()


def inventory():
    names = subprocess.check_output(["git", "ls-files", "-z", "--", "."], cwd=HERE)
    return sorted(item.decode() for item in names.split(b"\0")
                  if item and item.decode() != MANIFEST.name)


def check_links(files):
    for name in files:
        p = HERE / name
        if p.suffix != ".md":
            continue
        for match in re.finditer(r"\[[^\]\n]+\]\(([^\s()]+)\)", p.read_text("utf-8-sig")):
            target = unquote(match[1].split("#")[0])
            if target and "://" not in target and not target.startswith("mailto:"):
                assert (p.parent / target).exists(), (name, target)


def crosscheck():
    tasks = record("dispatch/results.json.gz")
    headroom = record("dispatch/headroom.json")
    for tag in ("base06", "base4"):
        real = tasks[tag]["groups"]["all"]
        assert real["n"] == headroom[tag]["n"] == 345
        for m, k in (("native", "native"), ("restricted", "actual")):
            assert abs(real["metrics"][m]["Recall@5"] - headroom[tag]["at"]["5"][k]) < 1e-12
        cases = record("dispatch/" + tag + "-ranks.json.gz")
        assert cases.keys() == record("dispatch/headroom-per-query.json.gz")[tag].keys()
    assert record("dispatch/audit.json")["status"] == "exact"
    assert headroom["exhaustive_prefix_checks"] == 1024
    sql = record("dispatch/sql-results.json")
    assert sql["construction"]["edges"] == 129073
    assert [sql["pools"][tag]["arms"]["candidate"]["with_setup"]
            for tag in ("base06", "base4")] == [235081, 235144]
    service = record("serving/results.json")
    assert record("serving/audit.json")["checked_receipts"] == 4140
    for tag, values in (("base06", [48692, 62969, 190009]), ("base4", [49394, 63855, 190656])):
        all_cases = service["pools"][tag]["groups"]["all"]
        assert [all_cases[a]["total"]["steps"] for a in ("json-lazy", "bind-lazy", "temp-lazy")] == values
        assert service["pools"][tag]["positives"] == sql["pools"][tag]["counts_verified"]
    for folder in ("serving/timing", "serving/timing/transaction"):
        timed = record(folder + "/results.json")
        assert timed["raw_sha256"] == digest(folder + "/measurements.json.gz")
        assert timed["timed_materialized_answers"] == 397440
        assert timed["blocks_per_group"] == 12
    control = record("serving/timing/transaction/transactions.json")
    assert control["common_begin"] == dict(connections_held_after_prepare=654, verified_groups=506)
    matched = record("serving/timing/transaction/results.json")
    for pool in matched["pools"].values():
        times = pool["all"]["panel_ms"]
        assert times["bind"]["median"] < times["json"]["median"] < times["temp"]["median"]
    depth = record("depth/audit.json")
    assert sum(depth[key]["exact_extrema_by_enumeration"] for key in ("qwen8", "codenib")) == 632
    ext = record("external/article-results.json.gz")
    assert ext["gradeable"] == record("external/opportunity.json")["sample_size"] == 87
    metrics = ext["groups"]["all_gold/explicit/all"]["metrics"]
    assert abs(metrics["native"]["Recall@5"] - metrics["path_history"]["Recall@5"]) < 1e-12
    assert record("external/opportunity.json")["counts"]["gold_supported_in_top20"] == 1
    solver = record("solver/results.json")
    assert solver["generation_calls"] == 30 and solver["missing"] == 0
    paper = record("manuscript/verification.json")
    for i, method in enumerate(("base", "graph")):
        arm = solver["overall"]["arms"][method]
        assert [arm[k] for k in ("n", "ok", "passed_examples", "oracle_examples")] == paper["downstream"][i]
        assert arm["inputs"] == 4050
    assert paper["pages"] == 4 and digest("manuscript/paper.pdf") == paper["paper_sha256"]
    demo = record("demo/check.json")
    assert demo["counts"] == dict(full_rank_tables=1725, gold_rows_checked=345, retraction_states=677)
    ui = record("demo/ui-check.json")
    assert digest("demo/graph-memory-demo.zip") == ui["zip_sha256"]
    for viewport in ui["viewports"].values():
        assert viewport["cases"] == 345 and viewport["focal_native_full_retracted"] == [16, 1, 9]
        assert viewport["errors"] == viewport["external_requests"] == viewport["horizontal_overflow"] == 0
    traces = record("trace_read/results.json")
    assert [traces[k] for k in ("source_sessions", "eligible_sessions", "contributing_sessions", "contributing_repositories")] == [300, 297, 208, 12]
    assert traces["scopes"]["all"]["n"] == traces["sequence_prefix_audits"] == 528
    assert [traces["coverage"][k] for k in ("repeat", "target_edge", "trigger", "changed")] == [151, 20, 3, 0]
    video = record("walkthrough/verification.json")
    assert digest("walkthrough/walkthrough.mp4") == video["file_sha256"]
    assert video["decoded_full_file"] and len(video["verified_scenes"]) == 9


def replay():
    checks = [
        ("depth", ["verify.py"]),
        ("dispatch", ["predict.py"]), ("dispatch", ["evaluate.py"]),
        ("dispatch", ["headroom.py"]), ("serving", ["audit.py"]),
        ("serving/timing", ["analyze.py"]), ("serving/timing", ["analyze.py", "--out", "transaction"]),
        ("external", ["rank_bugs.py"]), ("external", ["audit.py", "--article"]),
        ("external", ["opportunity.py"]), ("solver", ["verify.py"]),
        ("demo", ["build.py"]), ("demo", ["verify.py"]), ("demo", ["package.py"]),
    ]
    for folder, args in checks:
        subprocess.run([sys.executable, "-B", *args, "--verify"], cwd=HERE/folder, check=True)
    subprocess.run([sys.executable, "-B", "check.py"], cwd=HERE/"trace_read", check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal", action="store_true", help="Snapshot the fully staged round.")
    parser.add_argument("--replay", action="store_true", help="Re-execute additional local checks.")
    args = parser.parse_args()
    crosscheck()
    if args.replay:
        replay()
    if args.seal:
        manifest = {n: digest(n) for n in inventory()}
        MANIFEST.write_bytes((json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode())
    else:
        manifest = record(MANIFEST.name)
        assert all(digest(n) == h for n,h in manifest.items())
        if (HERE.parents[1] / ".git").exists():
            assert sorted(manifest) == inventory(), "tracked files differ from the manifest"
    check_links(manifest)
    print(f"Verified {len(manifest)} files and cross-study checks.")


if __name__ == "__main__":
    main()
