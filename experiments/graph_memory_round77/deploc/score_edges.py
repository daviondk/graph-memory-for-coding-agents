"""Evaluate the frozen three-run file predictions against PR_EXIST, with case-cluster resampling."""
import argparse
import ast
from collections import Counter, defaultdict
import json
import random
import statistics

from replay import ROOT, METHODS, digest, load, pack, save

UP = "https://raw.githubusercontent.com/CodeAssureLabs/subsystem-agents-localization/d1704ac22bd5ba4e39e29dbf27744bf5bfc6008e/"
SCORER_SHA = "228d631a2715e670b0ff3eb1cbb6cb4940e9cacf1a440ddf418edc71aee375d3"


def project():
    import requests
    source = requests.get(UP+"data/benchmark.json", timeout=30)
    source.raise_for_status()
    manifest = source.json()
    inputs = {r["id"]:r for r in load("inputs.jsonl.gz")}
    out = []
    for _, cases in manifest.items():
        for key, fields in cases.items():
            if key in inputs:
                assert fields["base_commit"] == inputs[key]["base"], key
                out.append({"id": key, "gold": sorted(set(fields["PR_EXIST"] or []))})
    assert len({r["id"] for r in out}) == len(out) == len(inputs)
    gold_sha = save("labels.jsonl.gz", sorted(out, key=lambda x:x["id"]))
    meta = {"release_file_sha256": digest(source.content), "projection_sha256": gold_sha,
            "projected": len(out), "eligible_nonempty": sum(bool(r["gold"]) for r in out)}
    (ROOT/"label_manifest.json").write_text(json.dumps(meta, indent=2)+"\n")


def official():
    import requests
    r = requests.get(UP+"scripts/common.py", timeout=30)
    r.raise_for_status()
    assert digest(r.content) == SCORER_SHA
    source = r.content.decode()
    defs = {"prf", "micro", "score_instance"}
    parts = [ast.get_source_segment(source, node) for node in ast.parse(source).body
             if isinstance(node, ast.FunctionDef) and node.name in defs]
    assert len(parts) == len(defs)
    env = {}
    exec("\n".join(parts), env)
    return env["micro"]


def inputs_and_outcomes():
    labels = {r["id"]:set(r["gold"]) for r in load("labels.jsonl.gz")}
    meta = {(r["id"],r["run"]):r for r in load("inputs.jsonl.gz")}
    rows = []
    for p in load("predictions.jsonl.gz"):
        key, run = p["id"], p["run"]
        inp = meta[(key,run)]
        gold = labels[key]
        if not gold:
            continue
        row = {"id": key, "run": run, "repo":inp["repo"], "active":p["active"],
               "ngold":len(gold), "npred":len(p["pred"]["BASE"])}
        base = set(p["pred"]["BASE"])
        for method, paths in p["pred"].items():
            chosen = set(paths)
            assert len(chosen) == row["npred"]
            row[method] = {"tp":len(chosen & gold), "gained":len((chosen-base) & gold),
                           "lost":len((base-chosen) & gold)}
        rows.append(row)
    return labels, rows


def summary(rows, method):
    runs = []
    for run in (1,2,3):
        part = [r for r in rows if r["run"]==run]
        tp = sum(r[method]["tp"] for r in part)
        npred = sum(r["npred"] for r in part)
        ngold = sum(r["ngold"] for r in part)
        runs.append({"P":tp/npred if npred else 0., "R":tp/ngold if ngold else 0.,
                     "F1":2*tp/(npred+ngold) if ngold else 0.,
                     "all_gold":sum(r[method]["tp"] == r["ngold"] for r in part), "TP":tp,
                     "FP":npred-tp, "FN":ngold-tp, "n":len(part)})
    return {"by_run":runs,"mean_micro_f1":statistics.mean(r["F1"] for r in runs),
            "mean_micro_precision":statistics.mean(r["P"] for r in runs),
            "mean_micro_recall":statistics.mean(r["R"] for r in runs),
            "macro_file_f1":statistics.mean(2*r[method]["tp"]/(r["npred"]+r["ngold"]) for r in rows),
            "macro_recall":statistics.mean(r[method]["tp"]/r["ngold"] for r in rows),
            "gained_target_occurrences":sum(r[method]["gained"] for r in rows),
            "lost_target_occurrences":sum(r[method]["lost"] for r in rows)}


def intervals(rows):
    by_key = defaultdict(dict)
    for r in rows:
        by_key[r["repo"],r["id"]][r["run"]]=r
    strata = defaultdict(list)
    for (repo,_), batch in by_key.items():
        strata[repo].append([[r["npred"]+r["ngold"],2*(r["EDGE"]["tp"]-r["BASE"]["tp"]),
                              2*(r["EDGE"]["tp"]-r["SWAP"]["tp"])] for _,r in sorted(batch.items())])
    rng = random.Random(7703)
    deltas = [[],[]]
    for _ in range(10_000):
        sample = [g for group in strata.values() for g in rng.choices(group,k=len(group))]
        totals = [[0,0,0] for _ in range(3)]
        for g in sample:
            for run, vals in enumerate(g):
                for i, v in enumerate(vals):
                    totals[run][i] += v
        for i in range(2):
            deltas[i].append(sum(t[i+1]/t[0] for t in totals)/3)
    return {f"EDGE_minus_{m}":[sorted(v)[249],sorted(v)[9749]] for m,v in zip(("BASE","SWAP"),deltas)}


def run(verify):
    for name, manifest, field in (("inputs","prediction_manifest","inputs_sha256"),
                                  ("predictions","prediction_manifest","predictions_sha256"),
                                  ("labels","label_manifest","projection_sha256")):
        assert digest(pack(load(name+".jsonl.gz"))) == json.loads((ROOT/(manifest+".json")).read_text())[field]
    labels, rows = inputs_and_outcomes()
    saved = {"eligible": len({r["id"] for r in rows}), "eligible_runs":len(rows),
             "activated":sum(r["active"] for r in rows),
             "active_tasks":len({r["id"] for r in rows if r["active"]}),
             "target_sizes":dict(sorted(Counter(len(v) for v in labels.values()).items())),
             "metrics":{m:summary(rows,m) for m in METHODS}, "interval_95":intervals(rows),
             "projects": {}}
    for repo in sorted({r["repo"] for r in rows}):
        rr = [r for r in rows if r["repo"]==repo]
        saved["projects"][repo] = {"tasks":len({r["id"] for r in rr}),"activated":sum(r["active"] for r in rr),
                                   "mean_micro_f1":{m:summary(rr,m)["mean_micro_f1"] for m in METHODS}}
    data = json.dumps(saved,indent=2)+"\n"
    if verify:
        assert data==(ROOT/"results.json").read_text()
        assert rows==load("paired.jsonl.gz")
        return
    micro = official()
    preds = load("predictions.jsonl.gz")
    for m in METHODS:
        for i, expected in enumerate(saved["metrics"][m]["by_run"], 1):
            actual = micro({r["id"]:r["pred"][m] for r in preds if r["run"]==i}, labels)
            assert all(abs(actual[k]-v)<1e-12 for k,v in expected.items()), (m,i,actual,expected)
    (ROOT/"results.json").write_text(data)
    save("paired.jsonl.gz",rows)
    print({m:s["mean_micro_f1"] for m,s in saved["metrics"].items()})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--project",action="store_true")
    p.add_argument("--verify",action="store_true",help="offline exact result and interval recomputation")
    a = p.parse_args()
    if a.project:
        project()
    else:
        run(a.verify)
