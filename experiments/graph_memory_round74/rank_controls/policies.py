"""Fixed-width fusion of two ranked address lists, using exact rational rank scores."""
from fractions import Fraction


def interleave(a, b):
    selected = []
    for source in (a, b, a):
        next_path = next((p for p in source if p not in selected), None)
        if next_path is not None:
            selected.append(next_path)
    return selected


def fuse(freq, fifo):
    pool = list(dict.fromkeys([*freq, *fifo]))
    weights = dict.fromkeys(pool, 0)
    for ranking in (freq, fifo):
        for rank, path in enumerate(ranking, 1):
            weights[path] += Fraction(1, 60 + rank)
    ordered = sorted(pool, key=lambda path: -weights[path])
    pinned = list(dict.fromkeys([*freq[:1], *ordered]))[:3]
    rows = {"frequency_first": interleave(freq, fifo), "pinned_rrf": pinned, "rrf": ordered[:3],
            "text_first": interleave(fifo, freq)}
    assert all(len(set(r)) == len(r) == min(3, len(pool)) for r in rows.values())
    return rows
