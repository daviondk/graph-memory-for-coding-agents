"""Explain one materialized file bitmap relative to any legal current group assignment."""
from functools import lru_cache
from itertools import combinations


@lru_cache(maxsize=32)
def variables(g):
    worlds = 1 << g
    universe = (1 << worlds)-1
    columns = []
    for j in range(g):
        block = 1 << j
        columns.append((universe // ((1 << block)+1)) << block)
    return universe,columns


def assignments(bits):
    while bits:
        low = bits & -bits
        yield low.bit_length()-1
        bits ^= low


def by_size(g, k):
    for js in combinations(range(g),k):
        yield sum(1 << j for j in js)


def explain(g, current, witnesses):
    universe,columns = variables(g)
    if not 0 <= current < (1 << g) or witnesses<0 or witnesses & ~universe:
        raise ValueError("Group assignment or bitmap out of range")
    if not witnesses:
        return dict(status="unreachable", nearest=None, pins=0, greedy=0)
    if (witnesses >> current) & 1:
        return dict(status="already_second", nearest=current, pins=None, greedy=None)
    # Keeping group j fixed removes exactly the worlds on its opposite side.
    compatible=[s if current & (1<<j) else universe^s for j,s in enumerate(columns)]
    nearest=min(assignments(witnesses),key=lambda w:((current^w).bit_count(),w))
    left=witnesses
    greedy=0
    while left:
        j=min(range(g),key=lambda j:(left & compatible[j]).bit_count())
        left &= compatible[j]
        greedy |= 1<<j
    # Greedy supplies a valid upper bound on the number of locks.
    for size in range(1,greedy.bit_count()+1):
        for js in combinations(range(g),size):
            left=witnesses
            for j in js:
                left &= compatible[j]
            if not left:
                return dict(status="changeable",nearest=nearest,pins=sum(1<<j for j in js),greedy=greedy)
    raise AssertionError("Greedy cover should be feasible")


def world_from_sources(mask, fixed, groups):
    if mask & fixed != fixed or any(mask & m not in (0,m) for m in groups):
        raise ValueError("Split or missing mandatory group")
    return sum(1<<j for j,m in enumerate(groups) if m & mask)


def sources_from_world(w,fixed,groups):
    return fixed | sum(m for j,m in enumerate(groups) if w & (1<<j))
