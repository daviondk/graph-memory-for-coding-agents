"""Minimum-cost protected groups that certify the initial first file against every withdrawal."""
from fractions import Fraction
from math import lcm


def file_values(events, fixed, groups):
    all_events = (1 << len(events)) - 1
    seen = 0
    for event_mask in (fixed, *groups):
        if event_mask <= 0 or event_mask & ~all_events or event_mask & seen:
            raise ValueError("Fixed and optional groups must be nonempty disjoint subsets of the events.")
        seen |= event_mask
    if seen != all_events:
        raise ValueError("Every event must belong to a group.")
    owner = {}
    for g, event_mask in enumerate([fixed, *groups], -1):
        for i in range(len(events)):
            if (event_mask >> i) & 1:
                assert i not in owner
                owner[i] = g
    assert len(owner) == len(events) and fixed
    scale = lcm(*(width for width, _ in events))
    bits = sum(len(paths) for _, paths in events)
    by_file = {}
    prices = [0] * len(groups)
    fixed_price = 0
    offset = 0
    for i, (width, paths) in enumerate(events):
        assert len(paths) == len(set(paths)) and 0 < len(paths) <= width
        group = owner[i]
        offset += len(paths)
        weight = (scale // width) << bits
        if group < 0:
            fixed_price += len(paths)
        else:
            prices[group] += len(paths)
        for pos, path in enumerate(paths):
            row = by_file.setdefault(path, {})
            row[group] = row.get(group, 0) + weight + (1 << (offset - pos - 1))
    return by_file, prices, fixed_price


def compile_cover(events, fixed, groups):
    by_file, prices, fixed_price = file_values(events, fixed, groups)
    leader = max(by_file, key=lambda p: sum(by_file[p].values()))
    base = by_file[leader]
    constraints = []
    for path, row in by_file.items():
        if path == leader:
            continue
        deltas = [base.get(i, 0) - row.get(i, 0) for i in range(len(groups))]
        worst = base.get(-1, 0) - row.get(-1, 0) + sum(min(0, v) for v in deltas)
        if worst <= 0:
            gains = [max(0, v) for v in deltas]
            constraints.append((1 - worst, gains))
            assert sum(gains) >= 1 - worst
    return leader, prices, fixed_price, constraints


def cost(mask, prices):
    return sum(c for g, c in enumerate(prices) if mask & (1 << g))


def protects(mask, constraints):
    return all(cost(mask, gains) >= need for need, gains in constraints)


def prune(mask, prices, constraints):
    for g in sorted(range(len(prices)), key=lambda g: (-prices[g], g)):
        other = mask & ~(1 << g)
        if other != mask and protects(other, constraints):
            mask = other
    return mask


def greedy(prices, constraints):
    deficits = [need for need, _ in constraints]
    mask = 0
    while any(deficits):
        best = None
        for g, price in enumerate(prices):
            if (mask >> g) & 1:
                continue
            score = sum(Fraction(min(d, gains[g]), d)
                        for d, (_, gains) in zip(deficits, constraints) if d)
            key = (score / price, -price, -g)
            if best is None or key > best:
                best = key
        assert best and best[0] > 0
        g = -best[2]
        mask |= 1 << g
        deficits = [max(0, d - gains[g]) for d, (_, gains) in zip(deficits, constraints)]
    return prune(mask, prices, constraints)


def solve(prices, constraints):
    backwards = prune((1 << len(prices)) - 1, prices, constraints)
    forward = greedy(prices, constraints)
    incumbent = min((backwards, forward), key=lambda mask: (cost(mask, prices), mask))
    best_price = cost(incumbent, prices)
    useful = [g for g in range(len(prices)) if any(row[g] for _, row in constraints)]
    suffix = [[0] * len(constraints) for _ in range(len(useful) + 1)]
    for i in reversed(range(len(useful))):
        suffix[i] = [s + row[useful[i]] for s, (_, row) in zip(suffix[i+1], constraints)]
    visited = 0

    def search(i, mask, spent, deficits):
        nonlocal incumbent, best_price, visited
        visited += 1
        if spent >= best_price:
            return
        if not any(deficits):
            best_price, incumbent = spent, mask
            return
        if i == len(useful) or any(d > a for d, a in zip(deficits, suffix[i])):
            return
        search(i+1, mask, spent, deficits)
        g = useful[i]
        after = [max(0, d - row[g]) for d, (_, row) in zip(deficits, constraints)]
        if after != deficits:
            search(i+1, mask | (1 << g), spent + prices[g], after)

    search(0, 0, 0, [need for need, _ in constraints])
    return {"exact": incumbent, "forward": forward, "backwards": backwards, "nodes": visited}


def audit_worlds(events, fixed, groups):
    """Literal world ranks; a bad retained superset falsifies a protected subset."""
    winners = []
    for mask in range(1 << len(groups)):
        active = fixed
        for g, group in enumerate(groups):
            if mask & (1 << g):
                active |= group
        scores, last = {}, {}
        for i, (width, paths) in enumerate(events):
            if active & (1 << i):
                for pos, path in enumerate(paths):
                    scores[path] = scores.get(path, 0) + Fraction(1, width)
                    last[path] = (i, -pos)
        winners.append(max(scores, key=lambda p: (scores[p], last[p])))
    leader = winners[-1]
    bad = [None if w == leader else mask for mask, w in enumerate(winners)]
    for g in range(len(groups)):
        bit = 1 << g
        for mask in range(len(bad)):
            if not (mask & bit) and bad[mask] is None:
                bad[mask] = bad[mask | bit]
    return leader, winners, bad
