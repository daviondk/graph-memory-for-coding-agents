"""Verify the frozen R79 archive. The default check needs only this repository and Python 3.10+.

--full additionally uses local benchmark snapshots and runs the exhibit smoke test on loopback.
Both levels read archived measurements; neither reruns inference or collects scientific timings.
"""
import argparse
from collections import defaultdict
import gzip
from hashlib import sha256
import json
from math import ceil, isclose
import os
from pathlib import Path
from statistics import median, mean
import subprocess
import tempfile
import sys

ROOT = Path(__file__).resolve().parent
EXP = ROOT.parent
MANIFEST = ROOT / "release_sha256.json"
TRANSIENT_DIRS = {"__pycache__", "tmp"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    path = Path(path)
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix == ".gz" else body)


def inventory():
    hashes = {}
    for directory, folders, files in os.walk(ROOT):
        relative = Path(directory).relative_to(ROOT).as_posix()
        folders[:] = sorted(f for f in folders if f not in TRANSIENT_DIRS
                            and not (relative == "video" and f.startswith(".capture-"))
                            and not (relative == "paper" and f.startswith(".draft-")))
        for name in sorted(files):
            path = Path(directory) / name
            if path != MANIFEST:
                hashes[path.relative_to(ROOT).as_posix()] = digest(path.read_bytes())
    return hashes


def compare_manifest():
    stored, current = read(MANIFEST), inventory()
    changed = sorted(name for name in stored.keys() & current.keys() if stored[name] != current[name])
    missing = sorted(stored.keys() - current.keys())
    extra = sorted(current.keys() - stored.keys())
    require(not (changed or missing or extra), f"changed={changed}, missing={missing}, extra={extra}")
    print(f"SHA-256 verified for {len(current)} files")


def verify_pins(base, pins):
    for name, value in pins.items():
        path = base / name
        require(digest(path.read_bytes()) == value, f"source digest mismatch: {path}")


def check_write():
    main = read(ROOT / "write/summary.json")
    cases = read(ROOT / "write/trace.json.gz")
    branch = read(ROOT / "write/branches/summary.json")
    cases_branch = read(ROOT / "write/branches/reads.json.gz")
    with_reads = [case for case in cases_branch if case["reads"]]
    require((len(cases_branch), len({case["uid"] for case in cases_branch})) == (68, 52),
            "denominators for all trajectories and distinct tasks")
    require((len(with_reads), len({case["uid"] for case in with_reads})) == (66, 50),
            "denominators for scored trajectories and distinct tasks")
    verify_pins(EXP, main["digests"])
    verify_pins(EXP, branch["sources"])
    keys = lambda rows: [(r["family"], r["uid"]) for r in rows]
    require(len(set(keys(cases))) == len(cases) == len(cases_branch) and
            set(keys(cases)) == set(keys(cases_branch)), "write task identities")
    for fam, panel in main["panels"].items():
        rows = [r for r in cases if r["family"] == fam]
        n = sum(len(r["read_provenance"]) for r in rows)
        require(n == panel["reads"] and len(rows) == panel["tasks"], fam)
        for capacity, methods in panel["capacities"].items():
            for method, result in methods.items():
                scores = [bit for r in rows for bit in r["results"][capacity][method]["hit"]]
                require(len(scores) == n and sum(scores) == result["hits"], (fam, capacity, method))
    for fam, panel in branch["panels"].items():
        rows = [r for r in cases_branch if r["family"] == fam]
        require(panel["nodes"] == sum(r["nodes"] for r in rows), fam)
        for scope in ("all", "new", "old", "lateral", "other_section", "continuation"):
            expected = panel["scopes"][scope]
            reads = [r for case in rows for r in case["reads"]
                     if scope == "all" or (scope == "new" and r["scope"] != "old") or scope == r["scope"]]
            require(len(reads) == expected["counts"]["reads"], (fam, scope))
            for i, plan in enumerate(branch["plans"]):
                require(sum(r["hit"][i] for r in reads) == expected["hits"].get(plan, 0), (fam, scope, plan))
        for plan, counts in panel["cost"].items():
            for name, value in counts.items():
                reduce = max if name == "peak" else sum
                require(value == reduce(r["cost"][plan].get(name, 0) for r in rows), (fam, plan, name))
    print("Write: per-read hit counts and address-update costs verified")


def check_feedback():
    base = ROOT / "feedback"
    verify_pins(EXP, read(base / "seal.json"))
    paired = read(base / "paired.json.gz")
    reports = read(base / "results.json")
    methods = set(reports["by_method"])
    require(len({(r["id"], r["method"], r["run"]) for r in paired}) == len(paired), "duplicate feedback case")
    specs = [([r for r in paired if r["method"] == m], v) for m, v in reports["by_method"].items()]
    main = [r for r in paired if r["method"] in methods - {"locagent"}]
    specs.append((main, reports["main"]))
    specs.extend(([r for r in main if r["repo"] == repo], v) for repo, v in reports["by_project"].items())
    for rows, result in specs:
        cells = defaultdict(list)
        for r in rows:
            cells[r["method"], r["run"]].append(r)
        for arm, scores in result["arms"].items():
            triples = [(sum(r["arms"][arm]["tp"] for r in cell), sum(r["n"] for r in cell),
                        sum(r["g"] for r in cell)) for cell in cells.values()]
            tp, n, g = map(sum, zip(*triples))
            require((tp, n - tp, g - tp) == (scores["tp"], scores["fp"], scores["fn"]), arm)
            require(isclose(mean(2*t/(a+b) for t, a, b in triples), scores["f1"], abs_tol=1e-14), arm)
    for name, effect in reports["paired"].items():
        left, right = name.split(" - ")
        diff = reports["main"]["arms"][left]["f1"] - reports["main"]["arms"][right]["f1"]
        require(isclose(diff, effect["delta"], abs_tol=1e-14), name)
    print("Feedback: paired denominators, micro-F1 per run, project panels and contrasts verified")


def check_strong():
    base = ROOT / "feedback/strong"
    verify_pins(EXP, read(base / "seal.json"))
    gold = read(base / "gold.json.gz")
    report = read(base / "results.json.gz")
    archive = read(base / "scores.json.gz")
    scores = {tuple(r[:5]): tuple(r[5:]) for r in archive}
    require(len(scores) == len(archive), "duplicate strong score")
    rebuilt = {}
    groups = defaultdict(list)
    for row in read(base / "predictions.json.gz"):
        kind, method, run, task = (row[k] for k in ("kind", "method", "run", "id"))
        labels = set(gold[task][kind])
        if not labels:
            continue
        origin = set(row["original"])
        choices = {"original": origin}
        for writer, arms in row["policies"].items():
            for feature, evidence in arms.items():
                choice = origin
                if evidence["swap"]:
                    remove, add = evidence["swap"]
                    require(remove in origin and add not in origin and evidence["probes"][-1] == [add, 200],
                            (task, writer, feature))
                    choice = (origin - {remove}) | {add}
                choices[writer + "_" + feature] = choice
        for arm, choice in choices.items():
            value = (len(choice & labels), len(choice), len(labels))
            key = (kind, method, run, task, arm)
            require(key not in rebuilt, key)
            rebuilt[key] = value
            groups[kind, method, arm, run].append(value)
    require(scores == rebuilt, "strong score rows reconstructed from sets and gold")
    reported = set()
    for kind, methods in report["systems"].items():
        for method, result in methods.items():
            for arm, stats in result["arms"].items():
                by_run = []
                for i, metrics in enumerate(stats["by_run"], start=1):
                    cell = (kind, method, arm, i)
                    reported.add(cell)
                    rows = groups[cell]
                    require(len(rows) == result["tasks"], cell)
                    tp, n, g = map(sum, zip(*rows))
                    require((tp, n - tp, g - tp) == (metrics["TP"], metrics["FP"], metrics["FN"]), cell)
                    f1 = 2*tp/(n+g)
                    require(isclose(f1, metrics["F1"], abs_tol=1e-14), cell)
                    by_run.append(f1)
                require(len(by_run) == result["runs"] and
                        isclose(mean(by_run), stats["mean"]["F1"], abs_tol=1e-14), (kind, method, arm))
                diff = mean(by_run) - result["arms"]["original"]["mean"]["F1"]
                require(isclose(diff, stats["delta"], abs_tol=1e-14), (kind, method, arm, "contrast"))
    require(reported == set(groups), "strong system/run coverage")
    print("Feedback/strong: set replacements, gold overlaps, F1 and method contrasts verified")

def check_episodes():
    base = ROOT / "episodes"
    verify_pins(EXP, read(base / "seal.json")["files"])
    inputs = {r["id"]: r for r in read(base / "inputs.json.gz")}
    gold = read(base / "labels.json.gz")
    scored = {}
    cases = read(base / "predictions.json.gz")
    require(len(inputs) == 26 and len(cases) == 104, "episode panel")
    seen = set()
    for r in cases:
        key = (r["id"], r["kind"], r["system"])
        require(key not in seen, key)
        seen.add(key)
        case = inputs[r["id"]]
        sets = [{p for p in paths if r["kind"] == "PR_EXIST" or case["source"][p]}
                for paths in case["attempts"][r["system"]]["pred"]]
        a, b, c = sets
        union = a | b | c
        majority = (a & b) | (a & c) | (b & c)
        linked = set().union(*(s for s in sets if s & majority))
        extras = sorted(union - majority, key=lambda p: (digest(("R79/"+p).encode()), p))
        controls = {"union": union, "last": c, "majority": majority, "linked": linked,
                    "early": a if a == b else linked, "size_hash": majority | set(extras[:len(linked-majority)])}
        require(controls == {k: set(v) for k, v in r["arms"].items()}, (key, "edit sets"))
        require(r["masks"] == {p: sum(1 << i for i, s in enumerate(sets) if p in s) for p in union},
                (key, "provenance masks"))
        labels = set(gold[r["id"]][r["kind"]])
        if labels:
            for arm, choice in controls.items():
                score_key = (r["window"], r["id"], r["system"], r["kind"], arm)
                scored[score_key] = (len(choice & labels), len(choice - labels), len(labels - choice))
    serialized = read(base / "scores.json.gz")
    require(len(serialized) == len(scored) and scored == {tuple(row[:5]): tuple(row[5:]) for row in serialized},
            "episode outcomes")
    for system, kinds in read(base / "results.json.gz").items():
        for kind in ("SRC", "PR_EXIST"):
            panel = kinds[kind]
            for window, part in [(None, panel), *panel["by_window"].items()]:
                for arm, metrics in part["arms"].items():
                    rows = [v for (w, _, s, k, a), v in scored.items()
                            if (window is None or w == window) and (s, k, a) == (system, kind, arm)]
                    tp, fp, fn = map(sum, zip(*rows))
                    require(len(rows) == part["eligible"] and
                            (tp, fp, fn) == (metrics["TP"], metrics["FP"], metrics["FN"]) and
                            isclose(metrics["F1"], 2*tp/(2*tp+fp+fn), abs_tol=1e-14), (window, system, kind, arm))
    print("Episodes: file sets, provenance masks and F1 reconstructed on all registered panels")


def check_stop():
    base = ROOT / "episodes/stop"
    strong = ROOT / "feedback/strong"
    result = read(base / "results.json.gz")
    counters = read(base / "token_projection.json.gz")
    source = read(strong / "scope.json.gz")
    labels = read(strong / "gold.json.gz")
    answers = {(r["method"], r["id"], r["run"]): set(r["files"]) for r in read(strong / "inputs.json.gz")}
    for system, kinds in result["orders"].items():
        for kind, panels in kinds.items():
            require(result["canonical"][system][kind] == panels["012"], (system, kind, "registered order"))
            require(set(panels) == {"012", "021", "102", "120", "201", "210"}, "episode permutations")
            for order, cuts in panels.items():
                policy = cuts["both"]
                saved = 0
                outcomes = 0
                totals = {"input": [0, 0, 0], "output": [0, 0, 0]}
                tp = pred = truth = 0
                for task, records in counters[system].items():
                    sets = [{p for p in answers[system, task, int(i)+1] if kind == "PR_EXIST" or source[p]} for i in order]
                    a, b, c = sets
                    stop = a == b
                    votes = (a & b) | (a & c) | (b & c)
                    require(votes == (a if stop else (a & b) | (c & (a ^ b))), (system, kind, order))
                    saved += stop
                    value = set(labels[task][kind])
                    if value:
                        tp += len(value & votes)
                        pred += len(votes)
                        truth += len(value)
                        outcomes += 1
                    for facet, counts in totals.items():
                        token_values = [records[int(i)][facet] for i in order]
                        if None not in token_values:
                            counts[0] += 1
                            counts[1] += sum(token_values)
                            counts[2] += token_values[-1] if stop else 0
                for facet, counts in totals.items():
                    require(counts == [policy[facet][key] for key in ("eligible", "total", "saved")],
                            (system, kind, order, facet))
                metrics = policy["metrics"]["majority"]
                require(saved == policy["skip_attempts"] and policy["attempts"] == 3*len(counters[system]) and
                        outcomes == metrics["eligible"] and metrics["changed"] == 0 and
                        metrics["early_f1"] == metrics["full_f1"] == 2*tp/(pred+truth), (system, kind, order))
    print("Episodes/stop: full-panel majority F1 and input/output savings verified in all six orders")


def percentiles(values):
    return {"p50": median(values), "p95": sorted(values)[ceil(.95 * len(values)) - 1]}


def check_time(base, relative=False):
    audit = read(base / "audit.json.gz")
    times = read(base / "times.json.gz")["raw"]
    summary = read(base / "summary.json")
    varied = set()
    if relative:
        family = {k: v["family"] for k, v in audit.items()}
    else:
        verify_pins(EXP, audit["sources_sha256"])
        family = {r[0]: r[1] for r in audit["selected"]}
        varied = {r[0] for r in audit["selected"] if r[6] != r[7]}
    require(set(times) == set(family), "timed task ids")
    for panel, report in summary.items():
        fam = panel.split("_")[0]
        ids = [k for k in family if family[k] == fam and ("distinct" not in panel or k in varied)]
        groups = [(None, report)] if relative else report["results"].items()
        for capacity, scenarios in groups:
            for scenario, score in scenarios.items():
                require(len(ids) == (score["tasks"] if relative else report["tasks"]), (panel, scenario))
                for method, expect in score["timing_us"].items():
                    samples = [(times[k][scenario][method]["ns"] if relative else times[k][capacity][scenario][method])
                               for k in ids]
                    require(all(len(s) == 6 and min(s) > 0 for s in samples), (panel, method, "repeats"))
                    require(percentiles([median(s)/1000 for s in samples]) == expect, (panel, scenario, method))
                    if relative:
                        memory = [times[k][scenario][method]["bytes"] for k in ids]
                        require(percentiles(memory) == score["peak_bytes"][method], (panel, scenario, method))
    print(f"{base.relative_to(ROOT)}: task medians and p95 verified from archived samples")


def check_routing():
    base = ROOT / "cert/routing"
    report = read(base / "summary.json")
    for panel, source in [("prospective", base), ("retrospective", ROOT / "cert/relative")]:
        audit = read(source / "audit.json.gz")
        windows = audit["windows"] if panel == "prospective" else audit
        times = read(source / "times.json.gz")["raw"]
        require(set(windows) == set(times), (panel, "task ids"))
        pools = defaultdict(list)
        for task, window in windows.items():
            family = window["family"]
            per_task = {}
            for sc, meta in window["scenarios"].items():
                row = {}
                for method, series in times[task][sc].items():
                    samples = series if panel == "prospective" else series["ns"]
                    require(len(samples) == (8 if panel == "prospective" else 6) and min(samples) > 0, (task, sc))
                    row[method] = median(samples)/1000
                plan = "Relative" if meta["files"] == 1 else "All"
                if panel == "prospective":
                    require(meta["plan"] == plan, (task, sc, "route"))
                else:
                    row["Route"] = row[plan]
                row["Ideal"] = min(row[m] for m in ("All", "One", "Relative"))
                pools[family, sc].append(row)
                per_task[sc] = row
            mixed = {m: (per_task["single"][m] + per_task["all"][m])/2 for m in per_task["all"]}
            pools[family, "equal_single_all"].append(mixed)
        for (family, sc), rows in pools.items():
            score = report[panel][family][sc]
            require(len(rows) == score["tasks"], (panel, family, sc))
            for method, stats in score["times_us"].items():
                values = [r[method] for r in rows]
                require(stats == {**percentiles(values), "mean": mean(values)}, (panel, family, sc, method))
    print("Cert/routing: measured and retrospective task-paired latency panels verified")


def check_native(base):
    verify_pins(base, read(base / "decision-seal.json"))
    results = read(base / "native-results.json")
    logs = read(base / "native-logs.json.gz")
    decisions = read(base / "decisions.json")
    calls = read(base / "calls.json")
    queries = read(base / "queries.json") if (base / "queries.json").is_file() else {}
    used = {q["call"] for q in queries.values()}
    require(set(results) == set(logs) == set(decisions), "native task ids")
    for task, result in results.items():
        patches = {"base": digest(b"")}
        for arm, row in decisions[task].items():
            used.add(row["call"])
            patches[arm] = digest(row["patch"].encode("utf-8"))
        require(patches == result["patches"] and set(patches.values()) ==
                set(logs[task]) == set(result["runs"]), (task, "patch identities"))
        f, p = map(set, (result["registered"]["f2p"], result["registered"]["p2p"]))
        require(f and p and not f & p, (task, "registered tests"))
        for key, raw in logs[task].items():
            run = result["runs"][key]
            require(digest(raw.encode("utf-8")) == run["log_sha"], task)
            statuses = {}
            for line in raw.splitlines():
                fields = line.split()
                if len(fields) >= 2 and fields[0] in {"PASSED", "FAILED", "SKIPPED", "ERROR", "XPASS", "XFAIL"}:
                    statuses[fields[1]] = fields[0]
            passed = {name for name, val in statuses.items() if val == "PASSED"}
            require(statuses == run["statuses"] and f | p <= statuses.keys(), (task, "pytest summary"))
            require(run["f2p"] == [len(passed & f), len(f)] and run["p2p"] == [len(passed & p), len(p)] and
                    (passed == f | p) == run["resolved"] and run["unexpected"] == len(passed - (f|p)),
                    (task, "resolved"))
    require(used == set(calls) and all(k == v["token_sha"] and v["n_input"] == 2400 and
            not v["transport_errors"] for k, v in calls.items()), "native calls")
    print(f"{base.relative_to(ROOT)}: patch identities and native outcomes verified from pytest logs")


def check_video():
    base = ROOT / "video"
    receipt = read(base / "verification.json")
    verify_pins(base, receipt["sha256"])
    states = receipt["states"]
    scenes = read(base / "timeline.json")
    require([r["scene"] for r in scenes] == ["single", "withdraw", "batch", "inspect"], "video timeline")
    require(scenes[0]["start"] == 0 and all(r["end"] > r["start"] for r in scenes) and
            all(a["end"] == b["start"] for a, b in zip(scenes, scenes[1:])), "video timeline intervals")
    require(set(states) == set(receipt["crop_errors"]) == {r["scene"] for r in scenes}, "video scene evidence")
    require(receipt["full_decode"] and all(max(v) < 10 for v in receipt["crop_errors"].values()),
            "archived frame comparisons")
    require(all(v["target_worlds"] == 8 and v["worlds"] == 32 for v in states.values()) and
            states["single"]["second"] != states["withdraw"]["second"] and
            states["withdraw"]["second"] == states["withdraw"]["target"] and
            states["batch"]["requested"] == 32 and states["single"]["requested"] == 1, "recorded exhibit states")
    require((ROOT / "paper/paper.pdf").read_bytes().startswith(b"%PDF-"), "paper PDF")
    print("Exhibit media: four recorded scenes, their archived frame checks and SHA pins verified")


def original_checks():
    commands = [
        ("write/replay.py", "--verify"), ("write/branches/check.py", "--verify"),
        ("feedback/forecast.py", "--verify"), ("feedback/grade.py", "--verify"),
        ("cert/study.py", "--verify"), ("cert/relative/check.py", "--verify"), ("cert/routing/check.py", "--verify"),
        ("benchmark/verify.py",), ("benchmark/followup/verify.py",),
        ("feedback/strong/verify.py",), ("episodes/verify.py",), ("episodes/stop/verify.py", "--verify"),
        ("exhibit/smoke.py", "--verify"), ("paper/build.py", "--verify"), ("video/record.py", "--verify"),
    ]
    for name, *args in commands:
        script = ROOT / name
        print(f"Running {name}", flush=True)
        env = dict(os.environ, PYTHONOPTIMIZE="0")
        proc = subprocess.run([sys.executable, "-B", str(script), *args], cwd=script.parent,
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if proc.returncode:
            sys.stdout.flush()
            sys.stderr.buffer.write(proc.stdout)
            proc.check_returncode()
        print(f"Passed {name}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--write-manifest", action="store_true", help="freeze current round file bytes")
    modes.add_argument("--verify", action="store_true", help="check SHA, pinned sources and archived results offline")
    parser.add_argument("--full", action="store_true",
                        help="also replay original checks, requires local benchmark source snapshots, NumPy, psutil, PyMuPDF, Pillow, Playwright/Chromium and FFmpeg")
    args = parser.parse_args()
    if args.full and not args.verify:
        parser.error("--full requires --verify")
    if args.write_manifest:
        manifest = inventory()
        with tempfile.NamedTemporaryFile(dir=EXP, delete=False) as handle:
            destination = Path(handle.name)
            handle.write((json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode())
        try:
            destination.replace(MANIFEST)
        finally:
            destination.unlink(missing_ok=True)
        print(f"Froze {len(manifest)} files in {MANIFEST.name}")
        return
    compare_manifest()
    check_write()
    check_feedback()
    check_strong()
    check_episodes()
    check_stop()
    check_time(ROOT / "cert")
    check_time(ROOT / "cert/relative", relative=True)
    check_routing()
    check_native(ROOT / "benchmark")
    check_native(ROOT / "benchmark/followup")
    check_video()
    if args.full:
        original_checks()
        compare_manifest()


if __name__ == "__main__":
    main()
