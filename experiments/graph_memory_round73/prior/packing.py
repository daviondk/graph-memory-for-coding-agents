"""Exact co-approval packing for independent earlier events and a pinned suffix."""
from collections import Counter, defaultdict
from math import lcm

import networkx as nx


def bmatch(rows, capacities):
    """Select a maximum number of rows under at most two binding capacities per row."""
    graph = nx.Graph()
    unrestricted = []
    halves = []
    for event, resources in rows:
        if not resources:
            unrestricted.append(event)
            continue
        left, right = ("a", event), ("b", event)
        graph.add_edge(left, right)
        halves.append((event, left, right))
        for half, resource in zip((left, right), resources):
            for slot in range(capacities[resource]):
                graph.add_edge(half, ("v", resource, slot))
        if len(resources) == 1:
            graph.add_edge(right, ("dummy", event))
    match = nx.max_weight_matching(graph, maxcardinality=True)
    partner = {v: w for edge in match for v, w in (edge, edge[::-1])}
    selected = unrestricted + [
        event for event, left, right in halves
        if left in partner and right in partner and partner[left] != right
    ]
    assert len(selected) == len(unrestricted) + len(match) - len(halves)
    return selected


def make_profile(events, first_required):
    unit = lcm(*(width for width, ids in events))
    weights = [unit // width for width, ids in events]
    fixed, latest, optional = Counter(), {}, defaultdict(list)
    for j, (_, ids) in enumerate(events):
        assert len(set(ids)) == len(ids)
        for offset, file in enumerate(ids):
            if j < first_required:
                optional[file].append(j)
            else:
                fixed[file] += weights[j]
                latest[file] = (j, -offset)
    return weights, fixed, latest, optional


def solve(events, profile, p, *, allow_matching=True):
    """Return yes/no/unknown, optional mask when yes, calls diagnostic."""
    weights, fixed, latest, optional = profile
    assert p in fixed and p not in optional
    above = sum((v, latest[r]) > (fixed[p], latest[p]) for r, v in fixed.items())
    stats = Counter()
    if above:
        return ("yes", 0, stats) if above == 1 else ("no", None, stats)
    # Safe integer increments for each rival, incorporating the actual pinned tie.
    def capacity(r):
        return fixed[p] - fixed[r] - int(latest.get(r, (-1, 0)) > latest[p])
    unsupported = False
    for q, ids in optional.items():
        required_gain = capacity(q) + 1
        if sum(weights[j] for j in ids) < required_gain:
            stats["unreachable_leader"] += 1
            continue
        gains = Counter()
        for j in ids:
            for r in events[j][1]:
                if r != q:
                    gains[r] += weights[j]
        binding = {r for r, gain in gains.items() if gain > capacity(r)}
        if not binding:
            stats["all_safe"] += 1
            return "yes", sum(1 << j for j in ids), stats
        # The effective row is the subset of constraints that can ever bind.
        relevant = [(j, tuple(r for r in events[j][1] if r in binding)) for j in ids]
        if len({weights[j] for j in ids}) != 1 or any(len(rs) > 2 for _, rs in relevant):
            unsupported = True
            stats["outside_packing"] += 1
            continue
        if not allow_matching:
            unsupported = True
            continue
        unit = weights[ids[0]]
        caps = {r: min(len(ids), capacity(r) // unit) for r in binding}
        stats["matching"] += 1
        chosen = bmatch(relevant, caps)
        if len(chosen) * unit >= required_gain:
            stats["matching_witness"] += 1
            return "yes", sum(1 << j for j in chosen), stats
    return ("unknown" if unsupported else "no"), None, stats


def order(events, active):
    """Independent literal oracle, using fractional scores and sorted tie fields."""
    from fractions import Fraction
    score, last = Counter(), {}
    for j, (width, paths) in enumerate(events):
        if active >> j & 1:
            for pos, p in enumerate(paths):
                score[p] += Fraction(1, width)
                last[p] = (j, -pos)
    return sorted(score, key=lambda p: (score[p], last[p]), reverse=True)

