"""Independent exact-multiplicative scoring and verification of ranks and outcomes."""
import argparse
import csv
from collections import Counter, defaultdict
from fractions import Fraction
from math import prod
from common import EXP, FIELDS, HERE, TIME, hashes, read, save


def exact_order(base, scores, n, field):
    evidence = {c: prod((Fraction(2 * (n + 1), 2 * df + 1) for df in scores[c][field]), start=1) for c in base}
    ordered = sorted(base, key=lambda c: (-evidence[c], base.index(c)))
    def score(c):
        return 2 * Fraction(1, 3 + base.index(c)) + (Fraction(1, 3 + ordered.index(c)) if evidence[c] > 1 else 0)
    return sorted(base, key=lambda c: (-score(c), base.index(c)))


def counts(records, labels, arm):
    placements = [next((n for n, doc in enumerate(r["arms"][arm][:10], 1) if doc in labels[r["target"]]["eligible"]), 0) for r in records]
    return ({f"hit{k}": sum(0 < n <= k for n in placements) for k in (1, 3, 5)} |
            {"mrr": float(sum((Fraction(1, n) for n in placements if n), Fraction(0)) / len(records))})


def extra_pair(records, labels, a, b, k):
    from grade import paired
    def evaluate(r, arm):
        return int(bool(set(r["arms"][arm][:k]) & set(labels[r["target"]]["eligible"])))
    return paired([evaluate(r,a)-evaluate(r,b) for r in records], [r["repo"] for r in records])


def check(raw=False):
    seal = read(HERE / "prediction-seal.json")
    assert seal == hashes(seal)
    inputs, predictions = (read(HERE / name) for name in ("overlaps.json.gz","predictions.json.gz"))
    labels = read(HERE / "labels.json.gz")["targets"]
    results = read(HERE / "results.json")
    assert len(inputs) == len(predictions) == len(labels) == 357
    totals, arm_counts = Counter(), Counter()
    for x, r in zip(inputs, predictions, strict=True):
        assert x["target"] == r["target"] and x["panel"] == r["panel"]
        seen = r["arms"]["base"]
        assert seen == x["baseline"] and set(x["scores"]) == set(seen) and len(seen) == len(set(seen))
        assert x["pool"] >= len(seen)
        carriers = ["base"] + (["reader"] if "reader" in r["arms"] else [])
        for carrier in carriers:
            base = r["arms"][carrier]
            for field in FIELDS:
                key = field if carrier == "base" else "reader_" + field
                expected = exact_order(base, x["scores"], x["pool"], field)
                assert expected == r["arms"][key], (x["target"], carrier, field)
                arm_counts[x["panel"]] += 1
        totals[r["panel"]] += 1
    extra, pools = {}, {}
    for panel in totals:
        records = [r for r in predictions if r["panel"] == panel]
        for arm, expected in results[panel]["metrics"].items():
            assert counts(records, labels, arm) == expected
        if panel == "lite":
            extra = {f"negative-{b}@{k}": extra_pair(records,labels,"negative",b,k) for k in (3,5) for b in ("base","bm25_outcome","unsigned")}
            extra["reader_negative-reader@3"] = extra_pair(records,labels,"reader_negative","reader",3)
        pools[panel] = {"targets":sorted(r["target"] for r in records), "repos":sorted({r["repo"].casefold() for r in records})}
    a, b = pools["lite"], pools["earlier_prs"]
    overlap = {"task_ids":len(set(a["targets"]) & set(b["targets"])),
               "repos":len(set(a["repos"]) & set(b["repos"]))}
    if raw:
        clocks = list(csv.DictReader((TIME / "full_chronology.csv").read_text(encoding="utf-8-sig").splitlines()))
        by_target = {r["target"]:(r["repo"].casefold(), int(r["target_pr"])) for r in clocks}
        assert set(labels) == set(by_target)
        first = {by_target[t] for t in a["targets"]}
        second = {by_target[t] for t in b["targets"]}
        overlap.update(unique_lite_prs=len(first), unique_extension_prs=len(second), shared_target_prs=len(first & second))
        # Confirm benchmark's alternate single-link convention using the already archived original order.
        old = read(EXP / "graph_memory_round60/benchmark/labels.json.gz")
        lrows = [r for r in predictions if r["panel"] == "lite"]
        alternate = {}
        for rule, choose in (("first",0),("last",-1)):
            normal = {v["task"]:{"eligible":[v["positive_ids"][choose]]} for v in old[:99]}
            alternate[rule] = {arm: counts(lrows,normal,arm)["hit1"] for arm in ("positive","unsigned","base","reader")}
        save(HERE / "overlap-provenance.json", dict(overlap=overlap, single_link=alternate))
    else:
        stored = read(HERE / "overlap-provenance.json")
        assert all(stored["overlap"][k] == v for k,v in overlap.items())
        overlap = stored["overlap"]
    return dict(rows=totals, validated_variant_orderings=arm_counts, all_point_estimates_exact=True, panel_overlap=overlap, posthoc=extra)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-overlap", action="store_true", help="regenerate target-PR overlap with the larger original archive")
    args = parser.parse_args()
    result = check(args.source_overlap)
    if args.source_overlap:
        save(HERE / "audit.json", result)
    else:
        assert result == read(HERE / "audit.json")
    print("Verified", result["validated_variant_orderings"], result["panel_overlap"])
