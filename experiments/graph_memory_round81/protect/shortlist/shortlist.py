"""Exact source protection for ordered top-3 and set-valued top-3 access."""
from fractions import Fraction
from math import gcd
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cover import file_values


def requirements(case, ordered):
    values, prices, fixed_price = file_values(*case)
    ranking = sorted(values, key=lambda p: sum(values[p].values()), reverse=True)
    top, rest = ranking[:3], ranking[3:]
    rules = []
    # Every required result must be present, including when there are no outsiders.
    for p in top:
        if -1 not in values[p]:
            rules.append((1, [int(g in values[p]) for g in range(len(prices))]))
    if ordered:
        pairs = list(zip(top, top[1:])) + [(top[-1], p) for p in rest]
    else:
        pairs = [(p, other) for p in top for other in rest]
    for p, q in pairs:
        left, right = values[p], values[q]
        delta = [left.get(g, 0) - right.get(g, 0) for g in range(len(prices))]
        floor = left.get(-1, 0) - right.get(-1, 0) + sum(min(0, v) for v in delta)
        if floor <= 0:
            rules.append((1 - floor, [max(0, v) for v in delta]))
    return top, prices, fixed_price, rules


def simplify(rules):
    unique = set()
    for need, row in rules:
        clipped = tuple(min(v, need) for v in row)
        divisor = gcd(need, *clipped)
        unique.add((need // divisor, tuple(v // divisor for v in clipped)))
    unique = sorted(unique)
    keep = []
    for need, row in unique:
        # If every normalized contribution of a second requirement is smaller,
        # satisfying the second is sufficient for the first.
        redundant = any((n, other) != (need, row) and
                        all(x * n >= y * need for x, y in zip(row, other))
                        for n, other in unique)
        if not redundant:
            keep.append((need, row))
    return keep, len(unique)


def fractional_certificate(upper, prices, rules):
    if upper == 0:
        return True
    for need, row in rules:
        budget = upper - 1
        gain = 0
        order = sorted((g for g,v in enumerate(row) if v),
                       key=lambda g: Fraction(row[g], prices[g]), reverse=True)
        for g in order:
            price = prices[g]
            if price > budget:
                # The remaining fractional item is the best possible gain per unit cost.
                if (need - gain) * price > row[g] * budget:
                    return True
                break
            gain += row[g]
            budget -= price
            if gain >= need:
                break
        else:
            if gain < need:
                return True
    return False


def literal_lists(case):
    events, fixed, groups = case
    result = []
    for mask in range(1 << len(groups)):
        active = fixed
        for g, event_mask in enumerate(groups):
            if (mask >> g) & 1:
                active |= event_mask
        scores, last = {}, {}
        for i, (width, paths) in enumerate(events):
            if active & (1 << i):
                for pos, p in enumerate(paths):
                    scores[p] = scores.get(p, 0) + Fraction(1, width)
                    last[p] = (i, -pos)
        result.append(tuple(sorted(scores, key=lambda p: (scores[p], last[p]), reverse=True)[:3]))
    return result


def robust_masks(worlds, ordered):
    reference = worlds[-1]
    matches = [order == reference if ordered else set(order) == set(reference) for order in worlds]
    safe = matches.copy()
    for g in range((len(worlds)-1).bit_length()):
        bit = 1 << g
        for mask in range(len(worlds)):
            if not (mask & bit):
                safe[mask] &= safe[mask | bit]
    return matches, safe
