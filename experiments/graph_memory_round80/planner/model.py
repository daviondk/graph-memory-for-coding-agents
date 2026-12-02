"""Fit on archived Claude medians and dispatch directly from query inputs."""
from math import fsum, lcm, log, log1p, sqrt, sumprod
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
CERT = HERE.parents[1] / "graph_memory_round79" / "cert"
sys.path.insert(0, str(CERT / "relative"))
from comparisons import PLANS
sys.path.insert(0, str(CERT))
import study
from operators import sort_or_cohort

PHYSICAL = tuple(PLANS)
FEATURES = ("n", "events", "mentions", "k", "groups", "pairs", "key_bits",
            "mentions_per_file", "requested_mentions_per_file", "fixed_requested_per_file")


def features(case, paths):
    events, fixed, groups, _ = case
    requested = set(paths)
    names = set()
    mentions = hits = mandatory_hits = width = 0
    denominator = lcm(*(den for den, _ in events))
    max_score = 0
    for i, (den, row) in enumerate(events):
        names.update(row)
        mentions += len(row)
        width = max(width, len(row))
        max_score += denominator // den
        in_request = len(requested.intersection(row))
        hits += in_request
        if fixed & (1 << i):
            mandatory_hits += in_request
    n, k = len(names), len(paths)
    pairs = k * (n - 1) - k * (k - 1) // 2
    key_bits = max_score.bit_length() + (len(events) * (width + 1)).bit_length()
    raw = (n, len(events), mentions, k, len(groups), pairs, key_bits,
           mentions / n, hits / k, mandatory_hits / k)
    return tuple(map(log1p, raw))


def positive_definite_solve(matrix, rhs):
    """Cholesky solve for the small regularized normal equations."""
    dimension = len(rhs)
    lower = [[0.0] * dimension for _ in rhs]
    for i in range(dimension):
        for j in range(i + 1):
            remainder = matrix[i][j] - sumprod(lower[i][:j], lower[j][:j])
            lower[i][j] = sqrt(remainder) if i == j else remainder / lower[j][j]
    forward = []
    for i in range(dimension):
        forward.append((rhs[i] - sumprod(lower[i][:i], forward)) / lower[i][i])
    solution = [0.0] * dimension
    for i in reversed(range(dimension)):
        upper = fsum(lower[j][i] * solution[j] for j in range(i + 1, dimension))
        solution[i] = (forward[i] - upper) / lower[i][i]
    return solution


def fit(design, costs):
    columns = list(zip(*design, strict=True))
    means = [fsum(column) / len(column) for column in columns]
    scales = [sqrt(fsum((value - avg) ** 2 for value in column) / len(column)) or 1.0
              for column, avg in zip(columns, means, strict=True)]
    z = [tuple((value - avg) / scale for value in column)
         for column, avg, scale in zip(columns, means, scales, strict=True)]
    matrix = [[sumprod(left, right) + (i == j) for j, right in enumerate(z)]
              for i, left in enumerate(z)]
    model = {}
    for plan in PHYSICAL:
        target = [log(row[plan]) for row in costs]
        center = fsum(target) / len(target)
        residual = [val - center for val in target]
        coef = positive_definite_solve(matrix, [sumprod(column, residual) for column in z])
        weights = [val / scale for val, scale in zip(coef, scales, strict=True)]
        model[plan] = [round(center - sumprod(weights, means), 12),
                       [round(w, 12) for w in weights]]
    return model


def training():
    jobs, selection = study.load()
    audit = study.read(CERT / "relative" / "audit.json.gz")
    timing = study.read(CERT / "relative" / "times.json.gz")["raw"]
    design, costs, size, ids = [], [], [], []
    for uid in selection:
        case, family, task, *_ = jobs[uid]
        if family != "claude":
            continue
        events, fixed, groups, target = case
        scalar = sort_or_cohort(events, fixed, groups, False)
        names = sorted(scalar)
        current = 1 << ((1 << len(groups)) - 1)
        changing = [p for p in names if scalar[p] and not scalar[p] & current]
        batches = {"single": [target], "changed": changing, "all": names}
        assert audit[uid]["family"] == family and audit[uid]["task"] == task
        assert study.digest([[p, format(scalar[p], "x")] for p in names]) == audit[uid]["sha256"]
        ids.append(uid)
        # A file occurs at most once in an individual result row. The count from
        # set intersection is therefore the exact number of requested mentions.
        assert all(len(set(row)) == len(row) for _, row in events)
        for scenario, paths in batches.items():
            assert len(paths) == audit[uid]["scenarios"][scenario]["files"]
            ns = {m: timing[uid][scenario][m]["ns"] for m in PHYSICAL}
            assert all(len(seq) == 6 and min(seq) > 0 for seq in ns.values())
            design.append(features(case, paths))
            size.append((log1p(len(paths)),))
            costs.append({m: median(seq) for m, seq in ns.items()})
    assert len(set(ids)) == 97 and len(costs) == 291
    return {"Cost": fit(design, costs), "Size": fit(size, costs), "features": list(FEATURES),
            "training_tasks": len(ids), "rows": len(costs), "uids_sha256": study.digest(ids)}


def choose_cost(model, x):
    return min(PHYSICAL, key=lambda m: model[m][0] + sumprod(model[m][1], x))


class Dispatcher:
    def __init__(self, models):
        self.models = models

    def cost_choice(self, case, paths):
        if len(paths) == 1:
            return "Relative"
        return choose_cost(self.models["Cost"], features(case, paths))

    def size_choice(self, case, paths):
        if len(paths) == 1:
            return "Relative"
        return choose_cost(self.models["Size"], (log1p(len(paths)),))

    def cost(self, case, paths):
        return PLANS[self.cost_choice(case, paths)](case, paths)

    def size(self, case, paths):
        return PLANS[self.size_choice(case, paths)](case, paths)

    def methods(self):
        return {**PLANS, "Route": route, "Size": self.size, "Cost": self.cost}


def route_choice(paths):
    return "Relative" if len(paths) == 1 else "All"


def route(case, paths):
    return PLANS[route_choice(paths)](case, paths)
