"""Verify the R76 release offline. Use --write-manifest after finalizing documents, then --verify."""
import argparse
from collections import defaultdict
import gzip
from hashlib import sha256
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
MANIFEST = HERE / "artifact-digests.json"
PROGRESS = REPO / "docs/progress-report-r76.md"
LOCAL = (
    "action/predict.py", "action/grade.py", "action/audit.py", "action/coverage.py",
    "action/cold/forecast.py", "action/cold/evaluate.py", "action/cold/check.py",
    "astar/study.py", "astar/audit.py", "binding/grade.py", "binding/audit.py", "routing/score.py",
    "scale/inventory.py", "scale/weighted.py", "scale/demo/build.py", "scale/demo/check.py",
)
SOURCES = ("binding/project_cards.py", "routing/predict.py")  # Optional installed local benchmark.
PRESENTATION = ("paper/verify.py", "video/record.py")
REQUIRED = (
    "REPORT_RU.md", "RELATED_RU.md", "verify_release.py", "action/REPORT_RU.md", "action/cold/REPORT_RU.md",
    "astar/REPORT_RU.md", "binding/REPORT_RU.md", "official/REPORT_RU.md", "routing/REPORT_RU.md",
    "scale/REPORT_RU.md", "transfer/REPORT_RU.md", "transfer/prediction_manifest.json", "transfer/results.json",
    "refill/REPORT_RU.md", "refill/results.json", "paper/paper.pdf", "paper/paper.tex",
    "paper/verification.json", "scale/demo/index.html", "video/walkthrough.mp4", "video/verification.json",
)
SKIP_DIRS = {".git", ".preview", ".partial", ".cache", "cache", "__pycache__", ".pytest_cache",
             ".mypy_cache", ".ruff_cache", ".venv", "node_modules"}
SKIP_ENDINGS = (".aux", ".log", ".out", ".toc", ".fls", ".fdb_latexmk", ".synctex.gz", ".blg",
                ".bbl", ".bcf", ".run.xml", ".pyc", ".pyo", ".tmp", ".part", ".partial", ".swp", "~")


def need(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return sha256_stream(f)


def sha256_stream(stream):
    h = sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(chunk)
    return h.hexdigest()


def read(name):
    p = HERE / name
    raw = gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()
    if name.endswith(".jsonl.gz"):
        return [json.loads(line) for line in raw.splitlines()]
    return json.loads(raw)


def inventory():
    files = []
    for directory, dirs, names in os.walk(HERE, followlinks=False):
        root = Path(directory)
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.lower().endswith(".partial")
                   and not d.lower().startswith(".work-")]
        for d in dirs:
            need((root / d).resolve() == root / d, f"Unexpected linked directory {root / d}")
        for name in names:
            p = root / name
            n = name.lower()
            if p == MANIFEST or n.endswith(SKIP_ENDINGS) or n.startswith(".partial") or ".partial." in n:
                continue
            need(p.resolve() == p, f"Unexpected linked file {p}")
            files.append(p)
    if PROGRESS.is_file():
        files.append(PROGRESS)
    return {f.relative_to(REPO).as_posix(): digest(f) for f in sorted(files)}


def verify_links(path):
    # Common relative Markdown links. Anchors are internal to the linked document.
    body = re.sub(r"(?ms)^[ ]{0,3}\x60\x60\x60.*?^[ ]{0,3}\x60\x60\x60[ \t]*$", "", path.read_text("utf-8-sig"))
    for dest in re.findall(r"\[[^\]\n]*\]\((<[^>]+>|[^()\s]+)\)", body):
        url = urlsplit(dest.strip("<>"))
        if url.scheme or url.netloc or not url.path:
            continue
        target = path.parent / unquote(url.path)
        need(target.exists(), f"Broken relative link in {path.relative_to(REPO)}: {dest}")


TEXT_EXTENSIONS = {".md", ".markdown", ".mdown", ".mkd", ".mdx", ".txt", ".text", ".rst", ".adoc", ".asciidoc"}


def issue_sets(predicted, gold):
    p, g = set(predicted), set(gold)
    def technical(paths):
        return {s for s in paths if Path(s.strip().lower()).suffix not in TEXT_EXTENSIONS}
    if technical(g):
        return technical(p), technical(g)
    return p, g


def official():
    # The published scorer obtains pinned source code online. Reproduce the five actual rankings
    # and cross-check projected task-level scores in memory. Never call that script's network entry point.
    spec = importlib.util.spec_from_file_location("r76_official_predictions", HERE / "official/predict.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    pm = read("official/prediction_manifest.json")
    lm = read("official/label_manifest.json")
    res = read("official/results.json")
    sha_by_input = {"inputs": pm["projection_jsonl_sha256"], "predictions": pm["prediction_jsonl_sha256"],
                    "file_labels": lm["projection_jsonl_sha256"], "paired": res["paired_jsonl_sha256"]}
    data = {}
    for name, expected in sha_by_input.items():
        fname = "official/" + name + ".jsonl.gz"
        with gzip.open(HERE / fname, "rb") as stream:
            need(sha256_stream(stream) == expected, f"{fname} content digest")
        rows = read(fname)
        data[name] = {r["id"]: r for r in rows}
        need(len(rows) == len(data[name]), f"Duplicate ID in {fname}")
    need(all(set(x) == set(data["inputs"]) for x in data.values()), "Official ID sets differ")
    bank = defaultdict(mod.Memory)
    for iid in sorted(data["inputs"], key=mod.key_parts):
        repo, _ = mod.key_parts(iid)
        fs = data["inputs"][iid]["files"]
        ranked = bank[repo].rank(fs)
        need(ranked == data["predictions"][iid]["orders"], f"Historical projection mismatch for {iid}")
        bank[repo].write(fs)
        lab, grades = data["file_labels"][iid], data["paired"][iid]
        if lab.get("loc"):
            for arm, ranks in ranked.items():
                truth = set(lab["loc"])
                score = sum(fs[i] in truth for i in ranks[:3]) / min(5, len(truth))
                need(math.isclose(score, grades["loc_recall3"][arm]), f"File recall mismatch for {iid}")
        if "issue" in lab:
            for arm, ranks in ranked.items():
                proposed, truth = issue_sets((fs[i] for i in ranks[:3]), lab["issue"])
                denom = len(truth) + len(proposed)
                score = 2 * len(proposed & truth) / denom if denom else 0
                need(abs(score - grades["issue_f1"][arm]) < 1e-12, f"IssueLoc task F1 for {iid}")
                need(int(bool(truth) and truth <= proposed) == grades["issue_all_files"][arm],
                     f"IssueLoc task complete coverage for {iid}")
    need(len(bank) == pm["repositories"] and len(data["inputs"]) == pm["instances"], "Official cohort")
    rows = list(data["paired"].values())
    loc = [r for r in rows if "loc_recall3" in r]
    issue = [r for r in rows if "issue_f1" in r]
    need([len(loc), len(issue), sum("issue_f1" in r for r in loc)]
         == [res["eligible"][k] for k in ("loc", "iss", "eligible_both")], "Official labelled cohorts")
    for mode in mod.METHODS:
        recall = sum(r["loc_recall3"][mode] for r in loc) / len(loc)
        f1 = sum(r["issue_f1"][mode] for r in issue) / len(issue)
        need(abs(recall - res["locagent"][mode]["Recall@3"]) <= .000051, f"Recall@3 for {mode}")
        need(abs(f1 - res["issueloc"][mode]["f1"]) < 1e-12, f"IssueLoc F1 for {mode}")


def transfer_projection():
    manifest = read("transfer/prediction_manifest.json")
    rows = read("transfer/inputs.jsonl.gz")
    initial = {r["id"] for r in read("official/inputs.jsonl.gz")}
    ids = {r["id"] for r in rows}
    overlap = {r["id"] for r in rows if r["panel"] == "overlap"}
    disjoint = {r["id"] for r in rows if r["panel"] == "disjoint"}
    need(ids == overlap | disjoint and len(ids) == len(rows) == manifest["total"], "Transfer cohort")
    need(overlap == ids & initial and disjoint == ids - initial and
         len(overlap) == manifest["overlap"] and len(disjoint) == manifest["disjoint"], "Transfer split")


def transfer_outcomes():
    res = read("transfer/results.json")
    inputs = {r["id"]: r for r in read("transfer/inputs.jsonl.gz")}
    preds = {r["id"]: r["orders"] for r in read("transfer/predictions.jsonl.gz")}
    labels = {r["id"]: r["gold"] for r in read("transfer/file_labels.jsonl.gz")}
    rows = read("transfer/paired.jsonl.gz")
    with gzip.open(HERE / "transfer/paired.jsonl.gz", "rb") as stream:
        need(sha256_stream(stream) == res["paired_jsonl_sha256"], "Transfer outcome digest")
    need({r["id"] for r in rows} == set(labels) and len(labels) == len(rows) == res["eligible"],
         "Transfer evaluation unit")
    need(set(inputs) - set(labels) == set(res["unlabeled"]), "Transfer missing labels")
    by_panel = defaultdict(list)
    micro = defaultdict(lambda: [0, 0])
    for r in rows:
        k = r["id"]
        need(r["panel"] == inputs[k]["panel"], "Transfer scoring panel assignment")
        by_panel[r["panel"]].append(r)
        for arm, order in preds[k].items():
            p, g = issue_sets((inputs[k]["files"][i] for i in order[:3]), labels[k])
            hits = len(p & g)
            denom = len(p) + len(g)
            mass = micro[r["panel"], arm]
            mass[0] += 2 * hits
            mass[1] += denom
            metrics = {"recall3": hits / len(g) if g else 0, "hit3": int(hits > 0),
                       "f1": 2 * hits / denom if denom else 0, "exact": int(p == g)}
            need(all(abs(v - r[m][arm]) < 1e-12 for m, v in metrics.items()), f"Transfer task metrics for {k}")
    names = {"recall3": "recall_at_3", "hit3": "hit_at_3", "f1": "f1", "exact": "exact_match"}
    for panel, subset in by_panel.items():
        stats = res["panels"][panel]
        need(len(subset) == stats["eligible"], "Transfer panel denominator")
        for arm, out in stats["metrics"].items():
            num, denom = micro[panel, arm]
            need(abs((num / denom if denom else 0) - out["micro_f1"]) < 1e-12, f"Transfer micro F1 {panel} {arm}")
            for field, official in names.items():
                value = sum(r[field][arm] for r in subset) / len(subset)
                need(abs(value - out[official]) < 1e-12, f"Transfer {panel} {arm} {field}")


def refill_baseline():
    primary = {r["id"]: r for r in read("transfer/inputs.jsonl.gz")}
    cards = read("refill/predictions.json.gz")
    need({r["id"] for r in cards} == set(primary) and len(cards) == len(primary), "Refill input cohort")
    for r in cards:
        raw = primary[r["id"]]
        need(raw["panel"] == r["panel"] and raw["files"][:3] == r["base"], "Refill candidate hand-off")
        for extra in r["extra"].values():
            need(extra is None or (extra not in r["base"] and len(r["base"]) < 3), "Illegal new address")
    paired = {r["id"]: r for r in read("transfer/paired.jsonl.gz")}
    rows = read("refill/per-task.json.gz")
    need({r["id"] for r in rows} == set(paired) and len(rows) == len(paired), "Refill grade cohorts")
    for r in rows:
        old = paired[r["id"]]
        base = r["choices"]["base"]
        need(r["panel"] == old["panel"] and abs(base["f1"] - old["f1"]["BASE"]) < 1e-12
             and base["recall"] == old["recall3"]["BASE"] and base["hit"] == old["hit3"]["BASE"],
             "Refill base and transfer base disagree")


def claims():
    official()
    base, cold, cover = [read("action/" + f + ".json") for f in ("results", "cold/results", "coverage")]
    for panel in base:
        a, c, h = base[panel]["overall"], cold[panel], cover[panel]
        need(a["n"] == c["n"] == h["actions"], f"{panel} matched actions")
        need(c["rank_metrics"]["decay"] == a["ranks"]["decay"], f"{panel} baseline score identity")
        need(c["hot_pool_hits"] == a["pool_hits"] == h["horizons"]["8"]["oracle_hits"], f"{panel} pool")
        need(c["hot_pool_hits"] + c["additional_cache_hits"] <= h["horizons"]["all"]["oracle_hits"],
             f"{panel} cold upper bound")
    b, audit, route = [read(f) for f in ("binding/results.json", "binding/audit.json", "routing/results.json")]
    need((b["n"], b["physical_calls"], b["logical_inferences"], b["linked_notes"]) ==
         tuple(audit[k] for k in ("assignments", "distinct_calls", "mapped_decisions", "source_edges")),
         "Model calls or historical links disagree")
    for side in ("A", "B"):
        need(route[side]["model"]["ok"] == b["hit1"][side + "_names"], "Routing model baseline")
    a = read("astar/results.json")
    need(sum(a["by_status"].values()) == a["queries"] and sum(a["admissibility"].values()) == a["total_worlds"],
         "A* oracle denominator")
    scale = read("scale/results.json")["strata"]["occurrences/all"]
    need(scale["saved"] == scale["short_cost"] - scale["min_cost"], "Weighted-cost accounting")
    if (HERE / "paper/verification.json").exists():
        paper = read("paper/verification.json")
        need(digest(HERE / "paper/paper.pdf") == paper["pdf_sha256"] and
             digest(HERE / "paper/paper.tex") == paper["tex_sha256"], "Paper digests")
        fields = {"queries": "queries", "reachable": "changeable", "strict": "strict",
                  "group_first_cost": "short_cost", "min_cost": "min_cost"}
        need(all(paper["weighted_claims"][k] == scale[v] for k, v in fields.items()), "Paper cost claims")
    if (HERE / "video/verification.json").exists():
        video = read("video/verification.json")
        movie = HERE / "video/walkthrough.mp4"
        need(digest(movie) == video["file_sha256"] and movie.stat().st_size == int(video["ffprobe"]["format"]["size"])
             and video["full_decode"], "Video digest or recorded validation")


def run(relative, *extra):
    path = HERE / relative
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    p = subprocess.run([sys.executable, "-B", "-X", "utf8", path.name, "--verify", *extra], cwd=path.parent,
                       env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if p.returncode:
        raise RuntimeError(f"{relative}\n{p.stdout.decode('utf-8', 'replace')[-2500:]}")
    print("PASS", relative, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true", help="Check published file set, claims and local replays (default)")
    mode.add_argument("--write-manifest", "--seal", action="store_true", help="Explicitly create or update the final manifest")
    mode.add_argument("--preflight", action="store_true", help="Test present scientific claims before final documents arrive")
    parser.add_argument("--sources", action="store_true", help="Also reproject the installed local benchmark traces")
    parser.add_argument("--presentation", action="store_true", help="Also check the PDF, local Chromium interactions and video")
    args = parser.parse_args()
    need(not sys.flags.optimize, "Use a Python interpreter with assertions enabled")
    sys.dont_write_bytecode = True
    file_hashes = inventory()
    if not args.preflight:
        for name in REQUIRED:
            need((HERE / name).is_file(), f"Release incomplete: {name}")
        need(PROGRESS.is_file(), f"Missing {PROGRESS.relative_to(REPO)}")
        for name in file_hashes:
            if name.endswith(".md"):
                verify_links(REPO / name)
        if not args.write_manifest:
            need(MANIFEST.is_file(), "No release manifest. Use --preflight while preparing the release.")
            signed = read(MANIFEST.name)
            differences = sorted(k for k in set(signed) | set(file_hashes) if signed.get(k) != file_hashes.get(k))
            need(not differences, "Release manifest differs: " + ", ".join(differences))
    claims()
    transfer_ready = (HERE / "transfer/prediction_manifest.json").is_file()
    if transfer_ready:
        transfer_projection()
        if (HERE / "transfer/results.json").is_file():
            transfer_outcomes()
    refill_ready = (HERE / "refill/results.json").is_file()
    if refill_ready:
        refill_baseline()
    if args.write_manifest:
        need(file_hashes == inventory(), "A file changed before manifest creation")
        raw = (json.dumps(file_hashes, sort_keys=True, indent=2) + "\n").encode()
        tmp = MANIFEST.with_suffix(".json.partial")
        tmp.write_bytes(raw)
        tmp.replace(MANIFEST)
        print(f"Recorded {len(file_hashes)} files. Run --verify to replay and verify the release.")
        return
    transfer_cmd = ("transfer/run_transfer.py",) if transfer_ready else ()
    refill_cmd = ("refill/forecast.py", "refill/score.py") if refill_ready else ()
    for cmd in LOCAL + transfer_cmd + refill_cmd + (SOURCES if args.sources else ()) + (PRESENTATION if args.presentation else ()):
        run(cmd)
    if args.presentation:
        run("scale/demo/check.py", "--browser")
    if not args.preflight:
        need(file_hashes == inventory() == read(MANIFEST.name), "A file changed during verification")
    if args.preflight:
        print(f"Preflight passed. Enumerated {len(file_hashes)} files; the final manifest was not checked.")
    else:
        print(f"Verified {len(file_hashes)} scientific files, recorded claims and offline replays.")


if __name__ == "__main__":
    main()
