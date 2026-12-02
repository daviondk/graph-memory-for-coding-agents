"""Independent fraction oracle for interleaved classes, expiry, fresh addresses and ties."""
from collections import Counter
from fractions import Fraction
from pathlib import Path
from random import Random
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "stream"))
from io72 import save
from engine import StreamMemory, prepare, recommend
from cohorts import compile_memory, top


def oracle(rows, mask, k):
    scores = Counter()
    latest = {}
    for j, row in enumerate(rows):
        if mask & (1 << j):
            for pos, p in enumerate(row):
                scores[p] += Fraction(1, len(row))
                latest[p] = (j, -pos)
    return sorted(scores, key=lambda p: (scores[p], latest[p]), reverse=True)[:k]


def check(rows, horizon, k):
    streaming = StreamMemory(horizon, k)
    worlds = 0
    for j, row in enumerate(rows):
        streaming.append(row)
        current = rows[max(0, j-horizon+1):j+1]
        hot = streaming.snapshot()
        weights = prepare(hot)
        compiled = compile_memory([(len(r), r) for r in current], k)
        emitted = set()
        for mask in range(1 << len(current)):
            expected = oracle(current, mask, k)
            assert expected == top(compiled, mask) == recommend(hot, weights, mask)
            for p in expected:
                last = max(i for i, ids in enumerate(current) if mask & (1 << i) and p in ids)
                emitted.add((last, p))
            worlds += 1
        assert {(i,p) for i,ids in enumerate(hot["anchors"]) for p in ids} == emitted
    return worlds


def study():
    fixtures = [
        ([[0,1,2,6], [3,4,5,6]], 2, 3),
        ([[0,1,2], [2,0,1], [1,2,0]], 2, 1),
        ([[1,3,7], [2], [4,5], [6], [7,2], [1,3,7]], 2, 2),
        ([[0,1,2,3], [3,4], [4,1], [0,1,2,3], [2,0]], 3, 5),
    ]
    assert oracle(fixtures[0][0], 3, 3)[0] == 6
    assert 6 not in {p for ids in fixtures[0][0] for p in ids[:3]}
    rng = Random(72091)
    totals = Counter()
    for _ in range(400):
        h, k, n = rng.randint(1,5), rng.randint(1,5), rng.randint(1,12)
        universe = range(rng.randint(2,12))
        rows = [rng.sample(universe, rng.randint(1, min(7,len(universe)))) for _ in range(n)]
        totals.update(masks=check(rows, h, k), windows=n, evictions=max(0, n-h), histories=1)
    return dict(random=totals, explicit=[dict(rows=rows, horizon=h, k=k, masks=check(rows,h,k)) for rows,h,k in fixtures])


if __name__ == "__main__":
    data = study()
    save(HERE / "stress.json", data, "--verify" in sys.argv)
    print(data["random"])
