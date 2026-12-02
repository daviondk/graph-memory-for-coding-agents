"""Reproduce the two sealed routes and enumerate the exact fixed-quota reference distribution."""
import argparse
from collections import Counter
from fractions import Fraction
from itertools import combinations
from math import ceil, comb
from statistics import mean

import grade
from predict import HERE, SOURCES, read, run, save


def audit():
    pred = read(HERE / "predictions.json.gz")
    raw = read(HERE / "observed.json.gz")
    result = read(HERE / "results.json")["scopes"]["all"]
    distribution = Counter({Fraction(0): 1})
    picked = Counter()
    branches = Counter()
    denominators = []
    for repo in SOURCES:
        rows = [r for r in pred if r["repo"] == repo]
        assert {r["id"] for r in rows} == set(raw[repo])
        off, gains = 0, []
        for r in rows:
            pairs = [p for p in raw[repo][r["id"]].values() if None not in p.values()]
            assert pairs
            values = {a: Fraction(sum(p[a] for p in pairs), len(pairs)) for a in ("ON", "OFF")}
            off += values["OFF"]
            gains.append(values["ON"] - values["OFF"])
            branches.update(f'{p["ON"]}{p["OFF"]}' for p in pairs)
            for mode, flag in r["arms"].items():
                picked[mode] += values["ON" if flag else "OFF"]
        quota = sum(r["arms"]["Link"] for r in rows)
        support = Counter(off + sum(c) for c in combinations(gains, quota))
        denominators.append(comb(len(rows), quota))
        assert support.total() == denominators[-1]
        joint = Counter()
        for a, n in distribution.items():
            for b, m in support.items():
                joint[a+b] += n*m
        distribution = joint
    n = len(pred)
    assert all(float(v/n) == result["arms"][m]["task_mean"] for m, v in picked.items())
    target = picked["Link"]
    mass = distribution.total()
    def percentile(q):
        reached = 0
        for v in sorted(distribution):
            reached += distribution[v]
            if reached >= ceil(mass*q):
                return float(v/n)
        raise ValueError(q)
    return dict(tasks=n, complete_pairs=branches.total(), outcome_pairs=dict(branches),
                quotas_permutations=denominators, equal_count_routes=mass,
                link=float(target/n), expectation=float(sum(v*c for v,c in distribution.items())/(n*mass)),
                central95=[percentile(.025), percentile(.975)],
                probability_equal_or_higher=sum(c for v,c in distribution.items() if v>=target)/mass,
                probability_strictly_higher=sum(c for v,c in distribution.items() if v>target)/mass,
                mass_by_sum_of_task_resolutions={str(v): distribution[v] for v in sorted(distribution)})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--upstream", action="store_true", help="recheck the two immutable author manifests")
    cli.add_argument("--record-audit", action="store_true")
    args = cli.parse_args()
    run(True, args.upstream)
    grade.run(True, args.upstream)
    value = audit()
    save("audit.json", value, not args.record_audit)
    print("Fixed-quota enumeration", value)
