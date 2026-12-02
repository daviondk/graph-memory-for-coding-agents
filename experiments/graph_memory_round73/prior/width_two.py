"""Independent rows of width 1 or 2, arbitrary pins and variable target support."""
from collections import Counter, defaultdict
from itertools import permutations, product
from pathlib import Path
from random import Random
import sys

from packing import order

HERE = Path(__file__).resolve().parent
R72 = HERE.parents[1] / "graph_memory_round72"
sys.path.insert(0, str(R72))
from io72 import save


def can_lead(rows, fixed, p, q, tag_p, score_p):
    base, last = Counter(), {}
    groups = defaultdict(list)
    for j, row in enumerate(rows):
        mass = 2 // len(row)
        if fixed >> j & 1:
            for i, r in enumerate(row):
                base[r] += mass
                last[r] = (j, -i)
            continue
        if p in row and j > tag_p[0]:
            continue
        if p not in row and q not in row:
            continue
        third = next((r for r in row if r not in (p, q)), None)
        groups[third].append((mass if p in row else 0, mass if q in row else 0,
                              q in row and (j, -row.index(q)) > tag_p,
                              third is not None and (j, -row.index(third)) > tag_p))
    need = score_p - base[p]
    if need < 0:
        return False
    if any((value, last[r]) > (score_p, tag_p) for r, value in base.items() if r not in (p, q)):
        return False
    possible = {(0, 0, last.get(q, (-1, 0)) > tag_p)}
    for r, ballots in groups.items():
        local = {(0, 0, False, False)}
        for a,b,tag_q,tag_r in ballots:
            local |= {(x+a, y+b, h or tag_q, f or tag_r) for x,y,h,f in local if x+a <= need}
        increments = set()
        for x,y,h,f in local:
            if r is not None:
                score = base[r] + x + y
                if score > score_p or score == score_p and (f or last.get(r, (-1, 0)) > tag_p):
                    continue
            increments.add((x,y,h))
        possible = {(x+a, y+b, h or f) for x,y,h in possible for a,b,f in increments if x+a <= need}
    return any(x == need and (base[q]+y > score_p or base[q]+y == score_p and h)
               for x,y,h in possible)


def feasible(rows, mandatory, p):
    assert all(1 <= len(row) <= 2 and len(row) == len(set(row)) for row in rows)
    candidates = set(r for row in rows for r in row)
    last_required = max((j for j,row in enumerate(rows) if mandatory >> j & 1 and p in row), default=-1)
    for j, row in enumerate(rows):
        if j < last_required or p not in row:
            continue
        tag = (j, -row.index(p))
        fixed = mandatory | 1 << j
        lower = sum(2 // len(z) for i,z in enumerate(rows) if fixed >> i & 1 and p in z)
        upper = sum(2 // len(z) for i,z in enumerate(rows) if i <= j and p in z)
        for target_score in range(lower, upper+1):
            if any(can_lead(rows, fixed, p, q, tag, target_score) for q in candidates - {p}):
                return True
    return False


def audit():
    totals = Counter()
    choices = [(i,) for i in range(3)] + list(permutations(range(3), 2))
    def check(rows, mandatory, universe):
        targets = set()
        for mask in range(1 << len(rows)):
            if mask & mandatory != mandatory:
                continue
            ranks = order([(len(z), z) for z in rows], mask)
            targets.update(ranks[1:2])
            totals["worlds"] += 1
        for p in universe:
            assert feasible(rows, mandatory, p) == (p in targets), (rows, mandatory, p)
            totals["queries"] += 1
            totals["yes"] += p in targets
        totals["pinned_histories"] += 1
    for rows in product(choices, repeat=3):
        for mandatory in range(8):
            check(rows, mandatory, range(3))
    rng = Random(73075)
    for _ in range(300):
        n = rng.randint(1, 8)
        rows = [rng.sample(range(5), rng.randint(1, 2)) for _ in range(n)]
        check(rows, rng.randrange(1 << n), range(5))
    return dict(totals, exhaustive="all 3-row ordered width-1/2 histories over 3 paths, all pin masks",
                random_histories=300, seed=73075)


if __name__ == "__main__":
    result = audit()
    save(HERE / "width-two.json", result, "--verify" in sys.argv)
    print(result)
