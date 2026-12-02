"""Subject-level audit of the polynomial control and the lower-bound constructions."""
from collections import Counter, defaultdict

from itertools import product, permutations
from pathlib import Path
from random import Random
import sys

from packing import make_profile, order, solve

HERE = Path(__file__).resolve().parent
R72 = HERE.parents[1] / "graph_memory_round72"
sys.path.insert(0, str(R72))
sys.path.insert(0, str(R72 / "slots"))
from io72 import read, save
from evaluate import windows
from second import encode


def proven_cases():
    pending = []
    summary = defaultdict(Counter)
    receipts = []
    for w in windows():
        events, mask = w["events"], w["blocks"][-1]
        cut = (mask & -mask).bit_length() - 1
        assert mask == (1 << len(events)) - (1 << cut)
        profile = make_profile(events, cut)
        for p in sorted(profile[1].keys() - profile[3].keys()):
            status, witness, calls = solve(events, profile, p)
            simple, _, _ = solve(events, profile, p, allow_matching=False)
            assert simple == "unknown" or simple == status
            summary[w["run"]]["simple_" + simple] += 1
            key = (w["run"], w["session"], w["stop"], p)
            if witness is not None:
                assert witness < 1 << cut
                assert order(events, witness | mask)[1] == p
            summary[w["run"]][status] += 1
            summary[w["run"]].update(calls)
            if len({width for width, ids in events}) == 1 and events[0][0] <= 3:
                summary[w["run"]]["narrow_uniform_targets"] += 1
                assert status != "unknown"
            receipts.append([*key, status, witness])
            pending.append((key, status))
    # The independent R72 evaluator sorted every completed world. Join only now.
    expected = {(run, session, stop, p): 2 in ranks
                for run, session, stop, mode, rows in read(R72 / "runnerup/per-target.json.gz")
                if mode == "independent" for p, _, ranks, *_ in rows}
    assert set(expected) == {key for key, status in pending} and len(expected) == len(pending)
    for key, status in pending:
        if status != "unknown":
            assert (status == "yes") == expected[key], (key, status, expected[key])
        else:
            summary[key[0]]["unknown_actually_yes"] += expected[key]
    return dict(summary), receipts


def synthetic():
    rng = Random(73073)
    counts = defaultdict(Counter)
    for width in (1, 2, 3):
        for i in range(250):
            n, m = rng.randrange(8), rng.randrange(1, 5)
            ids = list(range(1, 7))
            rows = [rng.sample(ids, width) for _ in range(n)]
            for j in range(m):
                row = rng.sample(ids, width - 1) + [0] if j == 0 or rng.random() < .5 else rng.sample(ids, width)
                rng.shuffle(row)
                rows.append(row)
            events = [(width, row) for row in rows]
            fixed = (1 << len(rows)) - (1 << n)
            status, witness, calls = solve(events, make_profile(events, n), 0)
            good = [mask for mask in range(1 << n) if order(events, fixed | mask)[1:2] == [0]]
            assert status == ("yes" if good else "no")
            assert witness in good if good else witness is None
            counts[width].update(histories=1, worlds=1 << n, yes=bool(good))
            counts[width].update(calls)
    return dict(counts)


def three_dm(t, triples):
    # IDs 0/1 are the protected file and designated sole leader. Others are disjoint.
    optional = [[1, *(2 + t * j + a for j, a in enumerate(tr))] for tr in triples]
    fixed = [[x] for x in range(2, 2 + 3*t) for _ in range(t-2)] + [[0] for _ in range(t-1)]
    new_id = 2 + 3*t
    for row in fixed:
        row.extend(range(new_id, new_id+3))
        new_id += 3
    return optional + fixed


def hardness():
    rng = Random(73074)
    cases = []
    edges = list(product(range(2), repeat=3))
    for mask in range(1 << len(edges)):
        cases.append((2, [e for j,e in enumerate(edges) if mask >> j & 1]))
    edges = list(product(range(3), repeat=3))
    counterexample = [(0, 0, 0), (0, 1, 1)]
    cases.append((3, counterexample))
    cases.extend((3, rng.sample(edges, rng.randrange(3, 10))) for _ in range(30))
    n_worlds = positive = spurious = 0
    for t, triples in cases:
        rows = three_dm(t, triples)
        events = [(4, row) for row in rows]
        m = len(triples)
        fixed = (1 << len(rows)) - (1 << m)
        triple_set = set(triples)
        oracle = any(all((j, perm1[j], perm2[j]) in triple_set for j in range(t))
                     for perm1 in permutations(range(t)) for perm2 in permutations(range(t)))
        specified = unrestricted = False
        for mask in range(1 << m):
            ordered = order(events, fixed | mask)
            specified |= ordered[:2] == [1, 0]
            unrestricted |= ordered[1:2] == [0]
        assert oracle == specified
        if t == 3 and triples == counterexample:
            assert unrestricted and not specified
        positive += specified
        spurious += unrestricted and not specified
        n_worlds += 1 << m
    return dict(histories=len(cases), worlds=n_worlds, designated_yes=positive,
                unrestricted_only=spurious, counterexample=counterexample)


def uniform_order(rows, mask):
    score, last = Counter(), {}
    for j, row in enumerate(rows):
        if mask >> j & 1:
            for i, p in enumerate(row):
                score[p] += 1
                last[p] = (j, -i)
    return sorted(score, key=lambda p: (score[p], last[p]), reverse=True)


def width_one_groups():
    data = read(R72 / "slots/reduction.json.gz")
    n_worlds = 0
    for r in data["records"]:
        rows = encode(r["n"], r["edges"], r["threshold"])
        # Uniform width 7; reversing events within the group preserves tie priority.
        groups = [[p] for row in rows for p in reversed(row)]
        required = (1 << len(rows)) - (1 << r["n"])
        expanded_fixed = (1 << len(groups)) - (1 << (7*r["n"]))
        for mask in range(1 << r["n"]):
            expanded = expanded_fixed | sum(127 << (7*j) for j in range(r["n"]) if mask >> j & 1)
            assert uniform_order(rows, required | mask) == uniform_order(groups, expanded)
        n_worlds += 1 << r["n"]
    return dict(histories=len(data["records"]), worlds=n_worlds, compared="entire ordered candidate list")


def main():
    panel, details = proven_cases()
    result = dict(real=panel, uniform=synthetic(), designated=hardness(), grouped=width_one_groups())
    for fname, payload in (("matching.json", result), ("per-target.json.gz", details)):
        save(HERE / fname, payload, "--verify" in sys.argv)
    print(result)


if __name__ == "__main__":
    main()


