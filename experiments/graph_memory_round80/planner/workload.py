"""Rebuild paired requests, verify prior batch identities and independent scalar prices."""
from collections import Counter
from hashlib import sha256
from itertools import combinations

from model import CERT, PHYSICAL, route_choice, study
from operators import masks, prepare, reference, sort_or_cohort

ROSTER = study.EXP / "graph_memory_round75" / "transfer" / "roster.json.gz"
OLD_AUDIT = CERT / "routing" / "audit.json.gz"


def new_batch(uid, k, names, prior):
    if len(names) <= k:
        return []
    order = sorted(names, key=lambda p: (study.digest(["R80-batch", uid, k, p]), p))
    for batch in combinations(order, k):
        if frozenset(batch) not in prior:
            return list(batch)
    return []


def scalar_prices(case):
    """Directly price every removed event and rank the surviving sequence."""
    events, fixed, groups, _ = case
    prepared = prepare(events)
    prices = {}
    full = (1 << len(groups)) - 1
    for kept, active in enumerate(masks(fixed, groups)):
        rank = reference(prepared, active)
        if len(rank) < 2:
            continue
        path = rank[1]
        removed = full ^ kept
        price = sum(len(row) for i, (_, row) in enumerate(events) if not active & (1 << i))
        candidate = price, removed.bit_count(), removed
        if path not in prices or candidate < prices[path]:
            prices[path] = candidate
    return prices


def prices_by_bitmap(case, answer):
    events, _, groups, _ = case
    weights = [sum(len(paths) for i, (_, paths) in enumerate(events) if group & (1 << i))
               for group in groups]
    removed_cost = [0]
    for weight in weights:
        removed_cost += [old + weight for old in removed_cost]
    full = len(removed_cost) - 1
    result = {}
    for path, bitmap in answer.items():
        best = None
        while bitmap:
            bit = bitmap & -bitmap
            removed = full ^ (bit.bit_length() - 1)
            candidate = removed_cost[removed], removed.bit_count(), removed
            if best is None or candidate < best:
                best = candidate
            bitmap ^= bit
        result[path] = best
    return result


def make_workload(dispatcher):
    audit = study.read(OLD_AUDIT)
    assert audit["archive_sha256"] == sha256(ROSTER.read_bytes()).hexdigest()
    roster = {w["key"]: w for w in study.read(ROSTER)}
    panels = {}
    requests = {}
    methods = dispatcher.methods()
    for uid, metadata in sorted(audit["windows"].items()):
        w = roster[uid]
        events, fixed, groups, target = (w[k] for k in ("events", "fixed", "groups", "target"))
        case = events, fixed, groups, target
        assert all(len(set(row)) == len(row) for _, row in events)
        assert w["family"] == metadata["family"] and study.digest(w["task"]) == metadata["task_sha256"]
        scalar = sort_or_cohort(events, fixed, groups, False)
        prices = scalar_prices(case)
        names = sorted(scalar)
        current = 1 << ((1 << len(groups)) - 1)
        old = {"single": [target], "all": names, "last": list(dict.fromkeys(events[-1][1])),
               "changed": [p for p in names if scalar[p] and not scalar[p] & current]}
        for label, paths in old.items():
            if paths:
                assert study.digest([[p, format(scalar[p], "x")] for p in paths]) == (
                    metadata["scenarios"][label]["digest"])
            else:
                assert label not in metadata["scenarios"]
        prior = {frozenset(paths) for paths in old.values()}
        batches = {"last": old["last"]}
        for k in (2, 4, 8):
            batch = new_batch(uid, k, names, prior)
            if batch:
                assert len(set(batch)) == k < len(names) and frozenset(batch) not in prior
                batches[f"k{k}"] = batch
        row = {"family": w["family"], "task": metadata["task_sha256"], "n": len(names),
               "e": len(events), "g": len(groups), "scenarios": {}}
        panels[uid] = row
        for label, paths in batches.items():
            truth = {p: scalar[p] for p in paths}
            truth_prices = {p: prices.get(p) for p in paths}
            for name, run in methods.items():
                answer = run(case, paths)
                assert answer == truth and prices_by_bitmap(case, answer) == truth_prices, (uid, label, name)
            choices = {"Route": route_choice(paths), "Size": dispatcher.size_choice(case, paths),
                       "Cost": dispatcher.cost_choice(case, paths)}
            assert all(value in PHYSICAL for value in choices.values())
            fingerprint = [[p, format(truth[p], "x"), truth_prices[p]] for p in paths]
            row["scenarios"][label] = {"paths": paths, "map_price_sha256": study.digest(fingerprint),
                                       "reachable": sum(p in prices for p in paths), "choice": choices}
            requests[uid, label] = case, paths, truth
    counts = Counter(v["family"] for v in panels.values())
    assert counts == {"moatless": 73, "codestory": 7}
    assert len({v["task"] for v in panels.values()}) == len(panels)
    return panels, requests
