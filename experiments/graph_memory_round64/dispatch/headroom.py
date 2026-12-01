"""Post-hoc ceiling for promotion of supported files, with input-anchor slots frozen."""
import argparse
from collections import Counter
import gzip
from itertools import permutations
import json
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
DEPTHS = (1, 5, 10, 20)


def read(name):
    with gzip.open(HERE / name, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def ceiling_order(native, anchors, supported, gold):
    mobile = [i for i in native if i not in anchors]
    promoted = supported & gold
    best = iter([i for i in mobile if i in promoted] +
                [i for i in mobile if i not in promoted])
    return [i if i in anchors else next(best) for i in native]


def finite():
    # Independent adjacent-promotion graph on four mobile items. Anchors only
    # select which mobile prefix is visible at a given physical depth.
    native = tuple(range(4))
    states = list(permutations(native))
    masks = [{i for i in native if mask & (1 << i)} for mask in range(16)]
    checked = 0
    for supported in masks:
        seen = {native}
        frontier = [native]
        while frontier:
            order = frontier.pop()
            for j in range(1, len(order)):
                if order[j] not in supported:
                    continue
                new = order[:j-1] + (order[j], order[j-1]) + order[j+1:]
                if new not in seen:
                    seen.add(new)
                    frontier.append(new)
        assert seen.issubset(states)
        for gold in masks:
            best = tuple(ceiling_order(native, set(), supported, gold))
            assert best in seen
            for k in range(1, 5):
                assert len(set(best[:k]) & gold) == max(len(set(s[:k]) & gold) for s in seen)
                checked += 1
    return checked


def evaluate(tag):
    rows = read(tag + "-inputs.json.gz")
    ranks = read(tag + "-ranks.json.gz")
    labels = read(tag + "-truth.json.gz")
    counts = Counter()
    by_depth = {k: [] for k in DEPTHS}
    per_query = {}
    for q, row in rows.items():
        native = ranks[q]["orders"]["native"]
        actual = ranks[q]["orders"]["restricted"]
        anchors = {i for i, p in enumerate(row["paths"]) if p in row["anchors"]}
        supported = set(ranks[q]["supported"])
        assert anchors.isdisjoint(supported)
        gold = {i-1 for i in labels[q]["original_ranks"]}
        denom = labels[q]["gold_size"]
        in_pool = gold & set(native)
        best = ceiling_order(native, anchors, supported, gold)
        counts.update(gold=denom, in_pool=len(in_pool), supported_gold=len(gold & supported),
                      supported_gold_top5=len(gold & supported & set(native[:5])),
                      matched_gold_anchor=len(gold & anchors))
        query = {}
        for k in DEPTHS:
            hits = [len(gold & set(order[:k])) for order in (native, actual, best)]
            assert max(hits[:2]) <= hits[2]
            query[str(k)] = hits
            by_depth[k].append(([v/denom for v in hits], hits[2] > hits[0]))
        per_query[q] = dict(gold_size=denom,hits=query)
    return dict(n=len(rows), occurrences=dict(counts), at={
        str(k): dict(native=mean(x[0][0] for x in vs), actual=mean(x[0][1] for x in vs),
                     ceiling=mean(x[0][2] for x in vs), improvable=sum(x[1] for x in vs))
        for k, vs in by_depth.items()}), per_query


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    summary = {"exhaustive_prefix_checks": finite()}
    trials = {}
    for tag in ("base06", "base4"):
        summary[tag], trials[tag] = evaluate(tag)
    packed = json.dumps(trials, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    file = HERE/"headroom-per-query.json.gz"
    result = HERE/"headroom.json"
    if args.verify:
        assert json.loads(gzip.decompress(file.read_bytes())) == trials
        assert json.loads(result.read_text("utf-8")) == summary
    else:
        file.write_bytes(gzip.compress(packed, mtime=0))
        result.write_bytes((json.dumps(summary, indent=2, sort_keys=True)+"\n").encode())
    print(json.dumps({tag: [summary[tag]["at"]["5"], summary[tag]["occurrences"]] for tag in trials}))


if __name__ == "__main__":
    main()
