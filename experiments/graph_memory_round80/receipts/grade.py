"""Re-score the sealed ID lists against the previous official path-only projection."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from math import ceil
from random import Random

import numpy as np

from predict import CONTROLS, HERE, MATCHED, OLD, hashed, persist, read

METHODS = (*MATCHED, *CONTROLS)
METRICS = ("hit1","hit3","mrr3","file_recall")


def score(ranking, gold):
    first = next((i for i, p in enumerate(ranking, 1) if p in gold), None)
    return [int(first == 1), int(first is not None), 0 if first is None else 6 // first,
            len(gold.intersection(ranking))]


def compare(rows):
    groups = sorted({r["repo"] for r in rows})
    pos = {k: i for i, k in enumerate(groups)}
    sizes = np.zeros(len(groups), dtype=np.int64)
    counts_gold = sizes.copy()
    rng = Random(803721)
    indices = np.array([rng.choices(range(len(groups)), k=len(groups)) for _ in range(10000)], dtype=np.int32)
    for r in rows:
        j = pos[r["repo"]]
        sizes[j] += 1
        counts_gold[j] += r["gold_count"]
    denom = sizes[indices].sum(axis=1)
    gold_denom = counts_gold[indices].sum(axis=1)
    out = {}
    for base in METHODS:
        if base == "JointPR":
            continue
        stats = {}
        for i, metric in enumerate(METRICS):
            ds = np.zeros(len(groups), dtype=np.int64)
            differences = [r["m"]["JointPR"][i] - r["m"][base][i] for r in rows]
            for r, d in zip(rows, differences, strict=True):
                ds[pos[r["repo"]]] += d
            scale = 6 if metric == "mrr3" else 1
            bootstrap = np.sort(ds[indices].sum(axis=1) / ((gold_denom if metric == "file_recall" else denom) * scale))
            overall = ds.sum() / ((counts_gold.sum() if metric == "file_recall" else sizes.sum()) * scale)
            ci = [round(float(bootstrap[ceil(len(bootstrap) * p)-1]), 12) for p in (.025, .975)]
            stats[metric] = {"delta": round(float(overall), 12), "ci95": ci,
                             "wins": sum(d > 0 for d in differences), "losses": sum(d < 0 for d in differences),
                             "ties": differences.count(0)}
        out[base] = stats
    return out


def run(verify):
    seal = read(HERE / "seal.json")["inputs_and_prediction_sha256"]
    assert sha256((HERE / "predictions.json.gz").read_bytes()).hexdigest() == seal["predictions.json.gz"]
    pred = read(HERE / "predictions.json.gz")
    labels = read(OLD / "official/observed.json.gz")
    gold = {hashed(r["id"]): set(r["gold"]) for r in labels}
    assert len(gold) == len(labels) == 111 and sum(map(len, gold.values())) == 173
    assert set(gold) == {r["id"] for r in pred["rows"]}
    counts, task_counts = Counter(), Counter()
    methods = {m: Counter() for m in METHODS}
    disagreements = {m: Counter() for m in METHODS}
    rows = []
    historical_calls = Counter()
    for r in pred["rows"]:
        truth = gold[r["id"]]
        pool = set(r["pool"])
        top = r["arms"]["JointPR"]
        counts.update(r["cost"])
        task_counts.update(k for k, v in r["cost"].items() if v > 0)
        task_counts["accepted"] += r["accepted"]
        task_counts["pool_has_gold"] += bool(truth & pool)
        counts["pool_gold"] += len(truth & pool)
        for i, v in enumerate(r["mix_fifo_source_cost"]):
            historical_calls[i] += v
        by_method = {}
        for name in METHODS:
            ranking = r["arms"][name]
            assert len(ranking) == len(set(ranking)) <= 3
            if name in MATCHED:
                assert set(ranking) <= pool and len(ranking) == min(3, len(pool))
            hits = by_method[name] = score(ranking, truth)
            methods[name].update(dict(zip(METRICS, hits, strict=True)))
            methods[name]["slots"] += len(ranking)
            diff = disagreements[name]
            diff["head_changed"] += ranking[:1] != top[:1]
            diff["order_changed"] += ranking != top
            diff["set_changed"] += set(ranking) != set(top)
            if set(ranking) != set(top):
                diff["set_change_intersects_gold"] += bool((set(ranking) ^ set(top)) & truth)
        rows.append({"id": r["id"], "repo": r["repo"], "gold_count": len(truth), "m": by_method})
    for name in METHODS:
        m = methods[name]
        m["mrr3"] = round(m["mrr3"] / (6 * len(rows)),12)
        m["found"] = m["file_recall"]
        m["file_recall"] = round(m["found"] / sum(map(len, gold.values())), 12)
    assert methods["four_card_fill"]["hit3"] == 64 and methods["mix_fifo"]["hit3"] == 66
    result = {"tasks": len(rows), "repos": len({r["repo"] for r in rows}), "gold": sum(map(len, gold.values())),
              "arms": methods, "joint_pr_minus": compare(rows), "joint_pr_disagreements": disagreements,
              "cost_or_support": counts, "tasks_with": task_counts, "prior_prs": pred["prior_prs"],
              "prior_path_links": pred["prior_path_links"], "mix_fifo_cost": [historical_calls[i] for i in range(4)],
              "inputs_bytes": pred["inputs_bytes"], "prediction_bytes": (HERE / "predictions.json.gz").stat().st_size,
              "bootstrap": {"replicates": 10000, "seed": 803721, "unit": "repo"},
              "gold_sha256": sha256((OLD / "official/observed.json.gz").read_bytes()).hexdigest()}
    persist("scores.json.gz", rows, verify)
    persist("results.json", result, verify)
    print("All", len(rows), "assignments; JointPR minus JointSum Hit@3:", result["joint_pr_minus"]["JointSum"]["hit3"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    run(cli.parse_args().verify)
