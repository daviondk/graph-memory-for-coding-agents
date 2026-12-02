"""Evaluate the frozen file rankings through both published scorers."""
import ast
import collections
import gzip
import importlib
import json
import math
from pathlib import Path
import random
import statistics
import sys
import tempfile

import torch

from predict import ROOT, ISS, LOC, METHODS, digest, fetch, key_parts, load_rows, save_rows

LOC_HASH = "efbdd208f438f450cc7798fb09e88a8d1e6a1b092f295e19e38b67967f352187"
ISS_HASH = {
    "common": "f8cc4af10a8243d4aa5100d5a6db95d7dee6987435b0f683b6859be5978ad2ae",
    "localization_eval/io": "f5706d7b33b5de86b22a0c86298b56539ef750c0fd135ac3c09d77275e71f8ba",
    "localization_eval/usage": "6a3b929106b83b2eec4842e206d3d00104c50b95cdd4c509f838b2ea3af39237",
    "localization_eval/metrics": "76d4d15fe94038e2a90da247054594aa04b10e6c09440e51be182a27e0b8f21d",
    "localization_eval/evaluator": "07efc462c6f22cbf376249ad9347793b1c044ef24aee3e141346ddf2fbea8422",
}


def pinned(url, expected):
    data = fetch(url)
    assert digest(data) == expected, url
    return data


def locagent_function(labels):
    source = pinned(LOC + "evaluation/eval_metric.py", LOC_HASH).decode()
    names = {"convert_solutions_dict", "cal_metrics_w_dataset", "div_no_nan", "acc_at_k", "recall_at_k"}
    tree = ast.parse(source)
    parts = [ast.get_source_segment(source, node) for node in tree.body
             if isinstance(node, ast.FunctionDef) and node.name in names]
    assert len(parts) == len(names)
    # File mode reduces edit_functions to its path. Preserve the author's numeric
    # evaluator and replace only I/O imports with the equivalent compact projections.
    bench = [{"instance_id": k, "edit_functions": v["loc"]} for k, v in labels.items() if "loc" in v]
    env = {"torch": torch, "collections": collections, "load_dataset": lambda *a, **kw: bench,
           "load_jsonl": lambda rows: rows}
    exec("from __future__ import annotations\n" + "\n".join(parts), env)
    env["METRIC_NAME"] = {"recall": "Recall", "acc": "Acc"}
    env["METRIC_FUNC"] = {"recall": env["recall_at_k"], "acc": env["acc_at_k"]}
    return env["cal_metrics_w_dataset"]


def issue_functions(where):
    root = Path(where) / "localization_bench"
    (root / "localization_eval").mkdir(parents=True)
    (root / "__init__.py").touch()
    (root / "localization_eval/__init__.py").touch()
    for name, sha in ISS_HASH.items():
        data = pinned(ISS + "localization_bench/" + name + ".py", sha)
        (root / (name + ".py")).write_bytes(data)
    sys.path.insert(0, where)
    try:
        ev = importlib.import_module("localization_bench.localization_eval.evaluator")
        metrics = importlib.import_module("localization_bench.localization_eval.metrics")
        return ev.evaluate_localization, metrics
    finally:
        sys.path.pop(0)


def paired_interval(rows, metric, method="MEM"):
    groups = collections.defaultdict(list)
    for row in rows:
        if metric in row:
            vals = row[metric]
            groups[key_parts(row["id"])[0]].append(vals[method] - vals["BASE"])
    deltas = [v for group in groups.values() for v in group]
    wins, losses = sum(v > 0 for v in deltas), sum(v < 0 for v in deltas)
    n = wins + losses
    p = min(1., (2 * sum(math.comb(n, k) for k in range(min(wins, losses) + 1)) / 2**n))
    pairs = [(sum(v), len(v)) for v in groups.values()]
    rng = random.Random(7601)
    bs = []
    for _ in range(10_000):
        sample = rng.choices(pairs, k=len(pairs))
        bs.append(sum(d for d, _ in sample) / sum(n_ for _, n_ in sample))
    bs.sort()
    return {"tasks": len(deltas), "repositories": len(groups), "mean_delta": statistics.mean(deltas),
            "wins": wins, "losses": losses, "ties": len(deltas)-n,
            "cluster_percentile_95": [bs[249], bs[9749]], "sign_test_descriptive_p": p,
            "repo_delta_sums_n": {k: [sum(v), len(v)] for k, v in groups.items()}}


def main():
    for name, manifest, field in [
        ("inputs", "prediction_manifest", "projection_jsonl_sha256"),
        ("predictions", "prediction_manifest", "prediction_jsonl_sha256"),
        ("file_labels", "label_manifest", "projection_jsonl_sha256"),
    ]:
        recorded = json.loads((ROOT / (manifest + ".json")).read_text(encoding="utf-8-sig"))
        assert digest(gzip.decompress((ROOT / (name + ".jsonl.gz")).read_bytes())) == recorded[field]
    inputs = {r["id"]: r["files"] for r in load_rows("inputs.jsonl.gz")}
    labels = {r["id"]: r for r in load_rows("file_labels.jsonl.gz")}
    preds = {r["id"]: {m: [inputs[r["id"]][i] for i in order] for m, order in r["orders"].items()}
             for r in load_rows("predictions.jsonl.gz")}
    assert set(inputs) == set(labels) == set(preds)
    loc_eval = locagent_function(labels)
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        iss_eval, metrics = issue_functions(temp)
        iss_labels = {(k, None): {"gold_files": v["issue"]} for k, v in labels.items() if "issue" in v}
        rows = []
        for k, methods in preds.items():
            row = {"id": k}
            if gold := labels[k].get("loc"):
                row["loc_recall3"] = {m: sum(f in gold for f in r[:3])/min(5, len(gold))
                                      for m, r in methods.items()}
            if "issue" in labels[k]:
                row["issue_f1"], row["issue_all_files"] = {}, {}
                for m, r in methods.items():
                    proposed, target = metrics.prepare_files_for_scoring(
                        r[:3], labels[k]["issue"], ignore_md_changes=True)
                    row["issue_f1"][m] = metrics.file_scores(proposed, target)["f1"]
                    row["issue_all_files"][m] = int(bool(target) and set(target) <= set(proposed))
            rows.append(row)
        summary = {"eligible": {"loc": sum("loc_recall3" in r for r in rows),
                                "iss": len(iss_labels),
                                "eligible_both": sum("loc_recall3" in r and "issue_f1" in r for r in rows)},
                   "locagent": {}, "issueloc": {}}
        for m in METHODS:
            lr = [{"instance_id": k, "found_files": v[m]} for k, v in preds.items()]
            res = loc_eval(lr, "found_files", "file", "", "test", [1,3,5], ["acc","recall"])
            summary["locagent"][m] = res
            assert abs(statistics.mean(r["loc_recall3"][m] for r in rows if "loc_recall3" in r)
                       - res["Recall@3"]) <= .000051
        for m in (*METHODS, "BASE_FULL"):
            ir = [{"instance_id": k, "predicted_files": v["BASE"] if m == "BASE_FULL" else v[m][:3]}
                  for k,v in preds.items() if (k,None) in iss_labels]
            all_metrics = iss_eval(iss_labels, ir, ignore_md_changes=True)
            z = {n: all_metrics[n] for n in ("instances_scored","precision","recall","f1","exact_match",
                                              "hit_at_3","micro_f1")}
            if m != "BASE_FULL":
                z["all_files_at_3"] = statistics.mean(r["issue_all_files"][m] for r in rows if "issue_f1" in r)
                assert abs(statistics.mean(r["issue_f1"][m] for r in rows if "issue_f1" in r) - z["f1"]) < 1e-12
            summary["issueloc"][m] = z
    summary["paired"] = {metric: paired_interval(rows, metric) for metric in ("loc_recall3", "issue_f1")}
    # Descriptive controls and predictor diagnostics requested after unblinding.
    summary["secondary_dir_paired"] = {metric: paired_interval(rows, metric, "DIR")
                                       for metric in ("loc_recall3", "issue_f1")}
    bins = {"one_to_three": (0, 3), "four_to_five": (4, 5), "six_plus": (6, float("inf"))}
    by_length = {}
    for key, (low, high) in bins.items():
        part = [r for r in rows if "loc_recall3" in r and low <= len(inputs[r["id"]]) <= high]
        by_length[key] = {"n": len(part), "correct": {m: sum(r["loc_recall3"][m] for r in part) for m in METHODS}}
    summary["loc_input_length_descriptive"] = by_length
    summary["changed_top3_sets"] = {m: sum(set(v["BASE"][:3]) != set(v[m][:3]) for v in preds.values())
                                     for m in METHODS}
    summary["loc_label_sizes"] = dict(sorted(collections.Counter(len(v["loc"]) for v in labels.values() if "loc" in v).items()))
    summary["paired_jsonl_sha256"] = save_rows("paired.jsonl.gz", rows)
    (ROOT / "results.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: {m: v[m] for m in ("BASE", "MEM")} for k,v in summary.items()
                      if k in ("locagent", "issueloc")}))


if __name__ == "__main__":
    main()
