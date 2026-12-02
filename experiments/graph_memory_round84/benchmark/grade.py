"""Evaluator side: decode full labels only after the archived slates have been published."""
import argparse
from collections import Counter
import json

import numpy as np

from common import cohorts, load, persist, prior_bytes
from predict import RULES, seal


def ceilings(row, gold):
    p = set(row["arms"]["Papr"])
    forced = set(row["arms"]["Forced"])
    k = len(p)
    remaining = gold - p
    outgoing = p - gold - {row["arms"]["Papr"][0]}
    known = not remaining
    any_local = known or (len(remaining) == 1 and remaining <= set(row["outside"]) and bool(outgoing))
    any_source = known or (len(remaining) == 1 and bool(p - gold))
    result = dict(budget=int(len(gold) <= k), any_one=int(any_source), protected_local=int(any_local),
                  proposed_pair=int(known or gold <= forced), baseline=int(known))
    assert list(result.values()) == sorted(result.values(), reverse=True)
    return result


def paired(pairs, indicators, groups):
    unique = sorted(set(groups))
    index = {name: i for i, name in enumerate(unique)}
    by_row = np.asarray([index[name] for name in groups])
    sizes = np.bincount(by_row, minlength=len(unique))
    differences = np.array([indicators[a] - indicators[b] for a, b in pairs])
    nets = np.stack([np.bincount(by_row, weights=diff, minlength=len(unique)) for diff in differences], axis=1)
    rng = np.random.default_rng(840202)
    intervals = []
    for _ in range(100):
        samples = rng.integers(len(unique), size=(100, len(unique)))
        intervals.append(nets[samples].sum(axis=1) / sizes[samples].sum(axis=1)[:, None])
    low, high = np.quantile(np.vstack(intervals), [.025, .975], axis=0)
    output = {}
    for j, (a, b) in enumerate(pairs):
        diff = differences[j]
        wins, losses = int(sum(diff > 0)), int(sum(diff < 0))
        output[f"{a}-{b}"] = dict(wins=wins, losses=losses, ties=len(diff) - wins - losses,
                                  delta=float(diff.mean()), ci=[float(low[j]), float(high[j])])
    return output


def aggregate(records, k):
    n = len(records)
    groups = [label["component"] for label, _ in records]
    arms = list(records[0][1]["arms"])
    ids = [label["row"] for label, _ in records]
    golds = [set(label["declared"]) for label, _ in records]
    indicators = {}
    totals, changes, swapped = {}, {}, {}
    for arm in arms:
        found = [len(set(row["arms"][arm]) & gold) for (_, row), gold in zip(records, golds)]
        success = np.array([f == len(g) for f, g in zip(found, golds)], dtype=np.int64)
        indicators[arm] = success
        totals[arm] = dict(all=int(success.sum()), any=sum(f > 0 for f in found),
                           mean_recall=sum(f / len(g) for f, g in zip(found, golds)) / n)
        swapped[arm] = {i for i, (_, row) in zip(ids, records) if row["arms"][arm] != row["arms"]["Papr"]}
        if arm not in {"Open", "Papr", "PaprRaw"}:
            changed, types = Counter(), Counter()
            for (_, row), gold in zip(records, golds):
                p = set(row["arms"]["Papr"])
                alt = set(row["arms"][arm])
                if alt != p:
                    old, new = (p-alt).pop(), (alt-p).pop()
                    changed["out_gold"] += old in gold
                    changed["in_gold"] += new in gold
                    types[f"out{int(old in gold)}_in{int(new in gold)}"] += 1
            changes[arm] = dict(swaps=len(swapped[arm]), membership=dict(changed), kinds=dict(types))
    pairs = [(name, "Papr") for name in arms if name != "Papr"]
    matched = {}
    for method in ("Hybrid", "Gate3"):
        for control in (method + "Hash", method + "Single"):
            pairs.append((method, control))
            first, second = swapped[method], swapped[control]
            assert len(first) == len(second)
            matched[method + "-" + control] = dict(swaps_each=len(first), same=len(first & second),
                                                    different_each=len(first - second))
    ceiling, costs = Counter(), Counter()
    diagnostics = {name: Counter() for name in RULES}
    for (_, row), gold in zip(records, golds):
        ceiling.update(ceilings(row, gold))
        costs["local_rank_slots"] += 20
        costs["papr_rank_slots"] += 5
        costs["local_distinct"] += row["union"]
        costs["papr_slate_plus_local_distinct"] += k + len(row["outside"])
        costs["eligible_proposals"] += row["incoming"] is not None
        costs["outside_candidates"] += len(row["outside"])
        for name, threshold in RULES.items():
            active = (threshold is not None and row["incoming"] is not None and
                      all(v >= t for v, t in zip(row["votes"], threshold)))
            if active:
                was, now = (gold <= set(row["arms"][key]) for key in ("Papr", "Forced"))
                diagnostics[name].update(swaps=1, wins=int(now and not was), losses=int(was and not now))
    assert ceiling["baseline"] == totals["Papr"]["all"]
    return dict(n=n, components=len(set(groups)), largest_component=max(Counter(groups).values()),
                totals=totals, pairs=paired(pairs, indicators, groups), matched=matched,
                changes=changes, costs=dict(costs), ceilings=dict(ceiling),
                gate_diagnostics={name: dict(v) for name, v in diagnostics.items()})


def grade():
    assert load("seal.json") == seal()
    labels = json.loads(prior_bytes("labels.json.gz"))
    predictions = load("predictions.json.gz")
    split = cohorts()
    for part in ("test", "dev"):
        assert split[part] == [i for i, l in enumerate(labels) if not l["abs"] and l["split"] == part]
    assert len(labels) == 500 and len(split["abs"]) == 30
    assert set(labels[i]["component"] for i in split["dev"]).isdisjoint(
        labels[i]["component"] for i in split["test"])
    training = load("train.json.gz")
    assert {str(i): [labels[i]["component"], labels[i]["declared"]] for i in split["dev"]} == training
    assert all(l["row"] == i for i, l in enumerate(labels))
    out = {}
    for k in (3, 5):
        rows = predictions[str(k)]
        assert len(rows) == len(labels) and all(labels[i]["declared"] for i in split["dev"] + split["test"])
        out[str(k)] = {}
        for part, ids in (("dev", split["dev"]), ("test", split["test"]), ("all", sorted(split["dev"] + split["test"]))):
            out[str(k)][part] = aggregate([(labels[i], rows[i]) for i in ids], k)
    assert [out[str(k)]["all"]["totals"]["PaprRaw"]["all"] for k in (3, 5)] == [426, 460]
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    out = grade()
    persist("results.json", out, args.verify)
    print("Held-out Hybrid - Papr:", out["3"]["test"]["pairs"]["Hybrid-Papr"])
