"""Audit the measured application traffic and compute exact per-panel trade-offs."""
import argparse
from collections import defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
PROTOCOL = "cc07621f6d4fd7e481f906e731864d29222f77a415e1d1a15bd31a6a705d0757"
COHORTS = ("new", "confirmation")
GRID = (0, 16, 64, 256, 1024)


def read_cases():
    costs = defaultdict(dict)
    ranks = {}
    paths = ["point_refill/new-frames.json.gz", "point_refill/confirm-frames.json.gz",
             "strong_controls/frames.json.gz"]
    for path in paths:
        cases = json.loads(gzip.decompress((ROUND / path).read_bytes()))["cases"]
        for key, case in cases.items():
            group, cap, width, policy, repo = key.split("/", 4)
            if policy not in {"threats", "frontier", "stateless", "full_map"}:
                continue
            assert ranks.setdefault((group, repo), case["rank_sha"]) == case["rank_sha"]
            rows = case["rows"]
            size = sum(len(bytes.fromhex(r[3])) + len(bytes.fromhex(r[4])) for r in rows)
            calls = sum(bool(r[3]) for r in rows)
            label = policy + width if policy in ("threats", "frontier") else policy
            budgets = ("1024", "4096") if policy == "stateless" else (cap,)
            for budget in budgets:
                methods = costs[group, budget, repo]
                assert label not in methods
                methods[label] = (size, calls)
    assert len(costs) == 24 and all(len(methods) == 10 for methods in costs.values())
    return costs


def charge(line, h):
    return line[0] + h * line[1]


def optimum(methods, h):
    optimum_cost = min(charge(line, h) for line in methods.values())
    return sorted(m for m,line in methods.items() if charge(line,h) == optimum_cost)


def envelope(methods):
    # All pairwise intersections partition the positive half-line into open cells.
    cuts = {Fraction(0)}
    for (a,b), (c,d) in combinations(methods.values(), 2):
        if b != d:
            h = Fraction(c-a, b-d)
            if h > 0:
                cuts.add(h)
    cuts = sorted(cuts)
    result = []
    for j,left in enumerate(cuts):
        sample = (left + cuts[j+1])/2 if j+1 < len(cuts) else left+1
        winners = optimum(methods,sample)
        at_left = optimum(methods,left)
        if result and result[-1]["open_interval"] == winners and at_left == winners:
            continue
        result.append(dict(from_h=str(left), at_boundary=at_left, open_interval=winners))
    return result


def summarize():
    assert sha256((HERE/"PROTOCOL.md").read_bytes()).hexdigest() == PROTOCOL
    costs = read_cases()
    panels = {}
    for group in COHORTS:
        for cap in ("1024", "4096"):
            projects = {repo: m for (g,k,repo),m in costs.items() if (g,k)==(group,cap)}
            methods = {m: tuple(sum(p[m][i] for p in projects.values()) for i in range(2))
                       for m in next(iter(projects.values()))}
            point, full = methods["threats12"], methods["full_map"]
            point_gap = point[1] - full[1]
            cutoff = str(Fraction(full[0]-point[0],point_gap)) if point_gap else None
            delta = {repo: m["frontier12"][0]-m["threats12"][0] for repo,m in projects.items()}
            leave_one_out = {repo: sum(delta.values())-v for repo,v in delta.items()}
            panels[group+"/"+cap] = dict(methods=methods, segments=envelope(methods),
                primary_savings_by_project=delta, savings_if_project_omitted=leave_one_out,
                point12_map_crossover=cutoff, projects=projects)
    transfer = {}
    for cap in ("1024", "4096"):
        for train,test in (COHORTS, COHORTS[::-1]):
            a,b = (panels[g+"/"+cap]["methods"] for g in (train,test))
            series = {}
            for h in GRID:
                choice = optimum(a,h)[0]
                oracle = optimum(b,h)
                best_cost = charge(b[oracle[0]],h)
                series[str(h)] = dict(choice=choice,oracle=oracle,cost=charge(b[choice],h),
                                        regret=charge(b[choice],h)-best_cost)
            transfer[train+"->"+test+"/"+cap] = series
    return dict(protocol=PROTOCOL, panels=panels, transfer=transfer)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    evidence = (json.dumps(summarize(),sort_keys=True,indent=2)+"\n").encode()
    output = HERE/"results.json"
    if args.verify:
        assert output.read_bytes() == evidence
    else:
        output.write_bytes(evidence)
    print("Verified raw bytes and RPCs for 12 projects, 2 capacities and 10 strategies.")
