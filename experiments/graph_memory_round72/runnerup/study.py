"""Exact second position by minimal coalitions for a challenger to a fixed target."""
from collections import Counter, defaultdict
from functools import lru_cache
from math import lcm
from pathlib import Path
from random import Random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "slots"))
from io72 import save
from evaluate import legal, prepare, reference, windows


def contributions(events, source_mask, weights):
    scores = Counter()
    latest = {}
    for j, (_, files) in enumerate(events):
        if source_mask & (1 << j):
            for position, p in enumerate(files):
                scores[p] += weights[j]
                latest[p] = (j, -position)
    return {p: (score, latest[p]) for p, score in scores.items()}


def study_window(events, required, groups):
    unit = lcm(*(width for width, _ in events))
    weights = [unit // width for width, _ in events]
    fixed = contributions(events, required, weights)
    changes = defaultdict(list)
    for group in groups:
        for q, (delta, when) in contributions(events, group, weights).items():
            changes[q].append((group, delta, when))
    targets = sorted(fixed.keys() - changes.keys())
    oracle = {p: set() for p in targets}
    prepared = prepare(events)
    worlds = legal(groups, required)
    for mask in worlds:
        for rank, p in enumerate(reference(prepared, mask), 1):
            if p in oracle:
                oracle[p].add(rank)
    counts = Counter(windows=1, eligible_targets=len(targets), oracle_worlds=len(worlds))
    hist = Counter()
    lengths = Counter()
    receipt = []
    @lru_cache(maxsize=None)
    def projected(mask):
        # This cache is for the method. It never consults the oracle's rank supports.
        return {p: rank for rank, p in enumerate(reference(prepared, mask), 1) if p in oracle}
    for p in targets:
        target = fixed[p]
        base_rank = 1 + sum(value > target for value in fixed.values())
        used = set()
        counts["base_" + ("first" if base_rank == 1 else "second" if base_rank == 2 else "below")] += 1
        witness = required if base_rank == 2 else None
        if base_rank == 1:
            for q, entries in changes.items():
                score, tag = fixed.get(q, (0, (-1, 0)))
                suffix_sum = [0] * (len(entries) + 1)
                suffix_tag = [(-1, 0)] * (len(entries) + 1)
                for pos in reversed(range(len(entries))):
                    _, delta, when = entries[pos]
                    suffix_sum[pos] = suffix_sum[pos + 1] + delta
                    suffix_tag[pos] = max(suffix_tag[pos + 1], when)
                def visit(i, selected, running, recent, mask):
                    counts["visited_nodes"] += 1
                    if (running, recent) > target:
                        # Discard a nonminimal winning coalition, since a minimal subset
                        # is explored separately and can only remove other challengers.
                        for j in selected:
                            max_tag = max([tag] + [entries[k][2] for k in selected if k != j])
                            if (running - entries[j][1], max_tag) > target:
                                return None
                        used.add(mask)
                        counts["minimal_coalitions_examined"] += 1
                        if projected(mask)[p] == 2:
                            return mask
                        return None
                    if i == len(entries) or (running + suffix_sum[i], max(recent, suffix_tag[i])) <= target:
                        return None
                    result = visit(i + 1, selected, running, recent, mask)
                    if result is not None:
                        return result
                    group, delta, when = entries[i]
                    return visit(i + 1, (*selected, i), running + delta, max(recent, when), mask | group)
                witness = visit(0, (), score, tag, required)
                if witness is not None:
                    break
        possible = witness is not None
        assert possible == (2 in oracle[p]), (p, witness, oracle[p])
        if possible:
            assert reference(prepared, witness)[1] == p and witness in worlds
            lengths[sum(bool(witness & g) for g in groups)] += 1
        counts["second"] += possible
        counts["interior_hole"] += min(oracle[p]) < 2 < max(oracle[p]) and not possible
        counts["nontrivial"] += base_rank == 1 and max(oracle[p]) >= 2
        hist[len(used)] += 1
        receipt.append([p, base_rank, sorted(oracle[p]), witness, len(used)])
    counts["shared_rank_evaluations"] = projected.cache_info().currsize
    return counts, hist, lengths, receipt


def small_history(events, required):
    p = 0
    plan = prepare([(len(row), row) for row in events])
    groups = [1 << i for i in range(len(events)) if not required & (1 << i)]
    all_masks = legal(groups, required)
    good = [mask for mask in all_masks if reference(plan, mask)[1:2] == [p]]
    limited = [mask for mask in all_masks if (mask ^ required).bit_count() <= 2]
    match = [mask for mask in limited if reference(plan, mask)[1:2] == [p]]
    assert bool(good) == bool(match)
    return min(((mask ^ required).bit_count() for mask in good), default=-1), len(all_masks), len(limited)


def synthetic():
    # The last source is required, so earlier ties against the target lose.
    need_two = small_history([[1, 2], [1, 3], [0, 4]], 4)
    joint = small_history([[1, 2], [1, 2], [0, 4]], 4)
    assert need_two[0] == 2 and joint[0] == -1
    rng = Random(72025)
    totals, lengths = Counter(), Counter()
    for _ in range(500):
        width = rng.randint(1, 7)
        n_optional = rng.randint(0, 10)
        other = list(range(1, width + rng.randint(2, 10)))
        rows = [rng.sample(other, width) for _ in range(n_optional)]
        compulsory = [0, *rng.sample(other, width-1)]
        rng.shuffle(compulsory)
        j = rng.randrange(n_optional + 1)
        rows.insert(j, compulsory)
        depth, worlds, limited = small_history(rows, 1 << j)
        totals.update(histories=1, masks=worlds, bounded=limited)
        lengths[depth] += 1
    return dict(counts=totals, minimal_size=lengths, two_required=need_two, coupled_challengers=joint)


def run():
    panels = {}
    detail = []
    for w in windows():
        events, blocks = w["events"], w["blocks"]
        mandatory = blocks[-1]
        independent = [1 << j for j in range(len(events)) if not mandatory & (1 << j)]
        options = [("independent", independent)]
        if w["run"] != "2":
            options.append(("grouped", blocks[:-1]))
        for kind, groups in options:
            counts, calls, lengths, rows = study_window(events, mandatory, groups)
            acc = panels.setdefault(w["run"] + "/" + kind,
                                    dict(counts=Counter(), calls_per_target=Counter(), witness_lengths=Counter()))
            acc["counts"].update(counts)
            acc["calls_per_target"].update(calls)
            acc["witness_lengths"].update(lengths)
            detail.append([w["run"], w["session"], w["stop"], kind, rows])
    return dict(panels=panels, synthetic=synthetic()), detail


if __name__ == "__main__":
    verify = "--verify" in sys.argv
    res, detail = run()
    save(HERE / "results.json", res, verify)
    save(HERE / "per-target.json.gz", detail, verify)
    for key, row in res["panels"].items():
        print(key, row)
    print(res["synthetic"])
