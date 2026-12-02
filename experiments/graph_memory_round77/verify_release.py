"""Verify R77 scientific files offline. Create or update its manifest explicitly with --write-manifest."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OLD = HERE.parent / "graph_memory_round76"
MANIFEST = HERE / "artifact-digests.json"
PROGRESS = REPO / "docs/progress-report-r77.md"

# Reuse stateless checksum and Markdown validation utilities from the archived release.
spec = importlib.util.spec_from_file_location("r76_release_utils", OLD / "verify_release.py")
utils = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(utils)
digest, need = utils.digest, utils.need

LOCAL = (
    "pins/study.py", "serving/bench.py", "point/study.py", "point/sparse/benchmark.py",
    "imports/forecast.py", "imports/grade.py", "imports/audit.py",
    "imports/multiread/forecast.py", "imports/multiread/evaluate.py", "imports/multiread/audit.py",
    "deploc/replay.py", "deploc/score_edges.py",
)
SECTIONS = ("pins", "serving", "point", "point/sparse", "imports", "imports/multiread", "deploc", "reader", "external_solver")
REQUIRED = (
    "REPORT_RU.md", "verify_release.py", *(f"{group}/REPORT_RU.md" for group in SECTIONS),
    "exhibit/verification.json", "exhibit/serve.py", "exhibit/index.html",
    "paper/paper.tex", "paper/paper.pdf", "paper/verification.json", "video/walkthrough.mp4",
    "video/captions.srt", "video/verification.json", "reader/grade_reader.py", "reader/results.json",
    "reader/inputs.json.gz", "reader/decisions.json.gz", "reader/calls.json.gz",
    "external_solver/study.py", "external_solver/summary.json", "external_solver/timings.json.gz",
)


def read(name):
    file = HERE / name
    raw = gzip.decompress(file.read_bytes()) if file.suffix == ".gz" else file.read_bytes()
    if name.endswith(".jsonl.gz"):
        return [json.loads(line) for line in raw.splitlines()]
    return json.loads(raw)


def inventory():
    paths = []
    for directory, dirs, names in os.walk(HERE, followlinks=False):
        root = Path(directory)
        dirs[:] = [d for d in dirs if d.lower() not in utils.SKIP_DIRS and
                   not d.lower().startswith((".work-", ".gpu-", ".partial")) and not d.lower().endswith(".partial")]
        for d in dirs:
            need((root / d).resolve() == root / d, f"Unexpected linked directory {root / d}")
        for name in names:
            low = name.lower()
            path = root / name
            if (path == MANIFEST or low.endswith(utils.SKIP_ENDINGS) or low.startswith((".partial", ".running", ".gpu-"))
                    or ".partial." in low):
                continue
            need(path.resolve() == path, f"Unexpected linked file {path}")
            paths.append(path)
    if PROGRESS.is_file():
        paths.append(PROGRESS)
    return {f.relative_to(REPO).as_posix(): digest(f) for f in sorted(paths)}


def pins_and_serving():
    pins = read("pins/summary.json")["panels"]
    demo = read("exhibit/verification.json")
    rows = read("pins/answers.json.gz")
    total = Counter()
    claude = {}
    for w in rows:
        for target, canonical, answers in w["rows"]:
            total[w["family"]] += len(answers)
            need(len(answers) == 1 << canonical.bit_count(), "Incomplete pin power set")
            if w["family"] == "claude":
                token = json.dumps([w["window"], target], separators=(",", ":"), ensure_ascii=True).encode()
                claude[sha256(token).hexdigest()] = (canonical.bit_count(), len(answers))
    need(dict(total) == demo["conditional_sparse_answers"] == {k:v.get("all_pin_queries",0) for k,v in pins.items()},
         "Exhibit and aggregate pin census disagree")
    for p in pins.values():
        need(p.get("individually_free_pairs",0) ==
             sum(p.get("joint_"+v,0) for v in ("free","impossible","surcharge")), "Pair categories")
    example = read("pins/example.json")
    need(demo["sql_worlds"] == 2 ** len(example["groups"]) and demo["pin_sets"] == len(example["answers"]),
         "Displayed instance dimensions")
    serve = read("serving/roster.json.gz")
    results = read("serving/results.json")
    need(set(serve) == set(sorted(claude)[:len(serve)]), "Serving panel is not the selected pin subset")
    for key, r in serve.items():
        need(claude[key] == (r["depth"],r["pins"]), "Serving costs for a different conditional query")
    need(results["all"]["n"] == len(serve) and
         results["four_or_more"]["n"] == sum(r["depth"] >= 4 for r in serve.values()), "Serving denominators")


def point_and_paper():
    point = {r["id"]:r for r in read("point/correctness.json.gz")}
    sparse = read("point/sparse/correctness.json.gz")
    need({r["id"] for r in sparse} == set(point) and len(point) == len(sparse), "Point query IDs")
    families, worlds = Counter(), Counter()
    for r in sparse:
        former = point[r["id"]]
        need((r["answer"],r["stats"],r["family"],r["task"],r["worlds"]) ==
             (former["answer"],former["stats"]["L"],former["family"],former["task"],former["world_stats"]["worlds"]),
             "Dense and sparse exact ranking or counters disagree")
        families[r["family"]] += 1
        worlds[r["family"]] += r["worlds"]
    study = read("point/results.json")
    archive = read("point/sparse/results.json")["by_family"]
    paper = read("paper/verification.json")
    for f, r in archive.items():
        need((r["queries"],r["worlds"]) == (families[f],worlds[f]) and
             worlds[f] == study[f]["exhaustive"]["worlds"], f"{f}: different cold population")
        need(paper["sparse_latency"][f] == r["all"]["query"], f"{f}: paper timing values")
    for rel, field in (("paper/paper.pdf","pdf_sha"), ("paper/paper.tex","tex_sha"),
                       ("pins/summary.json","pins_summary_sha"), ("exhibit/verification.json","server_verification_sha"),
                       ("paper/pins.png","pins_figure_sha")):
        need(digest(HERE / rel) == paper[field], f"Publication hash mismatch: {rel}")
    video = read("video/verification.json")
    movie = HERE / "video/walkthrough.mp4"
    need(digest(movie) == video["file_sha256"] and digest(HERE/"video/captions.srt") == video["captions_sha256"]
         and digest(OLD/"video/walkthrough.mp4") == video["source_mp4_sha256"] and video["full_decode"]
         and movie.stat().st_size == int(video["ffprobe"]["format"]["size"]), "Video artifact or upstream clip")


def external_solver():
    gold = {r["id"]:r["answer"] for r in read("point/sparse/correctness.json.gz")}
    report = read("external_solver/summary.json")
    log = read("external_solver/timings.json.gz")
    status = log["fields"].index("status")
    answer = log["fields"].index("answer")
    reason = log["fields"].index("reason")
    def check(key, result):
        if result[status] == "unknown":
            need(bool(result[reason]) and result[answer] is None, "Undiagnosed solver censoring")
        else:
            need(result[status] == ("unsat" if gold[key] is None else "sat") and result[answer] == gold[key],
                 f"External solver and sparse exhaustive oracle differ for {key}")
    audits = {}
    for key, result in log["audits"]:
        need(key not in audits, "Duplicate external solver audit")
        check(key,result)
        audits[key] = result[status]
    need(set(audits) == set(gold) and len(gold) == report["n"], "Solver cases differ from archived sparse panel")
    for outcome, n in Counter(audits.values()).items():
        need(n == report["audits"][outcome], "Solver audit status denominator")
    for _, key, _, result in log["raw"]:
        check(key,result)
    need(report["raw_observations"] == len(log["raw"]), "Solver measurement count")


def import_replays():
    rounds = read("imports/multiread/results.json")
    primary = read("imports/results.json")["panels"]
    audit = read("imports/multiread/audit.json")
    details = read("imports/multiread/per-action.json.gz")
    forecasts = read("imports/multiread/forecasts.json.gz")
    need(sum(map(len,details.values())) == audit["graded"] and sum(map(len,forecasts.values())) == audit["issued"],
         "Multi-source replay census")
    for f, rows in details.items():
        stats = rounds[f]["overall"]
        need((stats["n"],stats["tasks"]) == (len(rows),len({r["task"] for r in rows})), f"{f}: action denominator")
        if f in primary:
            old = primary[f]["overall"]
            need(old["n"] == stats["n"] and old["methods"]["first_import"]["hits"] == stats["policies"]["original"]["hits"]
                 and old["statuses"]["reachable_import"] == stats["oracle"]["original"]["explicit"],
                 f"{f}: original import control changed")
    old_ids = {r["task"] for f,rs in details.items() if f != "independent" for r in rs}
    need(old_ids.isdisjoint(r["task"] for r in details["independent"]), "Independent import transfer ID overlap")


def reader_edges():
    """Compare live-reader prompt anchors to the earlier model-free file ranking for every task and run."""
    sources = {(r["id"],r["run"]):r for r in read("deploc/inputs.jsonl.gz")}
    edge = read("deploc/results.json")
    menus = read("reader/inputs.json.gz")
    need(set(sources) == {(m["id"],m["run"]) for m in menus} and len(sources) == len(menus), "Reader task-run panel")
    for m in menus:
        r = sources[m["id"],m["run"]]
        ranking = r["ranking"]
        need(m["rev"] == r["base"] and m["base"] == ranking[:3] and
             m["original4"] == (ranking[3] if len(ranking)>3 else None), "Reader fixed first three and fourth candidate")
        need(m["from_a"] == next(iter(r["imports_a"]),None) and m["from_c"] == next(iter(r["imports_c"]),None),
             "Reader source-specific paths")
    if not (HERE/"reader/results.json").is_file():
        return
    results = read("reader/results.json")
    calls = read("reader/calls.json.gz")
    need(results["input_task_runs"] == len(menus) and results["eligible_tasks"] == edge["eligible"]
         and results["eligible_task_runs"] == edge["eligible_runs"], "Reader gold denominator")
    need(len(calls) == results["actual_experiment_cost"]["calls"] and
         sum(c["n_input"] for c in calls.values()) == results["actual_experiment_cost"]["input_tokens"] and
         sum(c["n_output"] for c in calls.values()) == results["actual_experiment_cost"]["output_tokens"],
         "Physical model call accounting")
    need(all(digest(HERE/"reader"/n) == h for n,h in results["files_sha256"].items()), "Reader sealed files")
    gold = {r["id"]:set(r["gold"]) for r in read("deploc/labels.jsonl.gz")}
    observed = read("reader/paired.jsonl.gz")
    need({(r["id"],r["run"]) for r in observed} == set(sources), "Reader decisions and source hand-offs differ")
    for row in observed:
        r = sources[row["id"],row["run"]]
        base = set(r["ranking"][:3])
        target = gold[row["id"]]
        for layout in ("A","B"):
            for policy in ("ACTIVE","BLANK","DIRECT","BASE4","LEXICAL","ORACLE"):
                choice = row["layouts"][layout][policy]
                candidate = base | ({choice["choice"]} if choice["choice"] is not None else set())
                need((choice["n"], choice["tp"]) == (len(candidate),len(candidate & target)),
                     "Reader per-task outcome disagrees with the original file labels")


def command(rel, extra=()):
    f = HERE / rel
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE":"1", "HF_HUB_OFFLINE":"1", "TRANSFORMERS_OFFLINE":"1"}
    p = subprocess.run([sys.executable,"-B","-X","utf8",f.name,"--verify",*extra], cwd=f.parent,
                       env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if p.returncode:
        raise RuntimeError(f"{rel}\n{p.stdout.decode('utf-8','replace')[-2500:]}")
    print("PASS",rel,*extra,flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify",action="store_true",help="Check the published release and run local replays (default)")
    mode.add_argument("--write-manifest","--seal",action="store_true",help="Create/replace the completed release manifest")
    mode.add_argument("--preflight",action="store_true",help="Check available outcomes before all reports are final")
    parser.add_argument("--presentation",action="store_true",help="Also verify local SQLite/browser interaction, PDF and video")
    args = parser.parse_args()
    need(not sys.flags.optimize, "Use a Python interpreter with assertions enabled")
    inventory_before = inventory()
    if not args.preflight:
        for name in REQUIRED:
            need((HERE/name).is_file(), f"Release incomplete: {name}")
        need(PROGRESS.is_file(), f"Missing {PROGRESS.relative_to(REPO)}")
        for name in inventory_before:
            if name.endswith(".md"):
                utils.verify_links(REPO/name)
        if not args.write_manifest:
            need(MANIFEST.is_file(), "No release manifest. Use --preflight while preparing the release.")
            signed = read(MANIFEST.name)
            diff = sorted(k for k in set(signed)|set(inventory_before) if signed.get(k) != inventory_before.get(k))
            need(not diff, "Release manifest differs: " + ", ".join(diff))
    pins_and_serving()
    point_and_paper()
    import_replays()
    reader_edges()
    solver_ready = (HERE / "external_solver/summary.json").is_file()
    if solver_ready:
        external_solver()
    if args.write_manifest:
        need(inventory_before == inventory(), "A tracked artifact changed before manifest creation")
        raw = (json.dumps(inventory_before,sort_keys=True,indent=2)+"\n").encode()
        tmp = MANIFEST.with_suffix(".json.partial")
        tmp.write_bytes(raw)
        tmp.replace(MANIFEST)
        print(f"Recorded {len(inventory_before)} release files; run --verify --presentation to replay.")
        return
    for cmd in LOCAL:
        command(cmd)
    if solver_ready:
        command("external_solver/study.py")
    if (HERE/"reader/results.json").is_file():
        command("reader/grade_reader.py")
    if args.presentation:
        command("exhibit/verify.py",("--browser",))
        command("paper/verify.py")
        command("video/record.py")
    if args.preflight:
        print("Offline preflight passed. No final manifest checked.")
    else:
        need(inventory_before == inventory() == read(MANIFEST.name), "A release file changed during verification")
        print(f"Verified {len(inventory_before)} release files and all requested offline replays.")


if __name__ == "__main__":
    main()
