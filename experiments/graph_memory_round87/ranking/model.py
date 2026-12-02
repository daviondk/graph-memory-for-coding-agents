"""An address-blind conditional choice model over the files in completed search results."""
from collections import Counter
import math
import numpy as np


FLAT = ("current", "recency", "log_age", "log_count", "last_position_inverse",
        "best_position_inverse", "inverse_last_width", "inverse_search_rank",
        "log_confirmed_opens", "inverse_distinct_open_rank")
GRAPH = ("max_jaccard", "max_age_weighted_jaccard", "sum_age_weighted_jaccard",
         "current_x_max_jaccard")


def encode(rows, confirmed):
    """Emit the same flat features and candidate order for both fitted rankers."""
    assert rows and all(len(set(row)) == len(row) for row in rows)
    recent = {f: i for i, f in enumerate(dict.fromkeys(reversed(confirmed)), 1)}
    counts = Counter(confirmed)
    search = list(dict.fromkeys(f for row in reversed(rows) for f in row))
    current = set(rows[-1])
    occurrences = {f: [] for f in search}
    for age, row in enumerate(reversed(rows)):
        row_set = set(row)
        overlap = len(row_set & current)
        combined = len(row_set | current)
        for pos, f in enumerate(row, 1):
            # f belongs to this source. Removing it discounts the intersection
            # only when current also contains f, and always discounts the union.
            both = int(f in current)
            jaccard = (overlap - both) / (combined - 1) if combined > 1 and age else 0.0
            occurrences[f].append((age, pos, len(row), jaccard))
    features = []
    positional = []
    for srank, f in enumerate(search, 1):
        history = occurrences[f]
        age, position, width, _ = history[0]
        overlap = max(p[3] for p in history)
        attenuated = [score / (1 + past) for past, _, _, score in history]
        features.append([
            int(f in current), 1 / (1 + age), math.log1p(age), math.log1p(len(history)),
            1 / position, max(1 / p for _, p, _, _ in history), 1 / width, 1 / srank,
            math.log1p(counts[f]), 1 / recent[f] if f in recent else 0.0,
            overlap, max(attenuated), sum(attenuated), overlap * int(f in current),
        ])
        positional.append(sum(1 / ((1 + past) * pos) for past, pos, _, _ in history))
    matrix = np.array(features, dtype=float).reshape(len(search), len(FLAT) + len(GRAPH))
    freq = sorted(range(len(search)), key=lambda i: -len(occurrences[search[i]]))
    weighted = sorted(range(len(search)), key=lambda i: -positional[i])
    return search, matrix, freq, weighted


def pack(groups, columns):
    matrices = [mat[:, :columns] for mat, target in groups]
    assert all(len(mat) for mat in matrices)
    sizes = np.array([len(mat) for mat in matrices])
    starts = np.r_[0, np.cumsum(sizes)[:-1]]
    X = np.ascontiguousarray(np.concatenate(matrices))
    truth = starts + np.array([target for mat, target in groups])
    assert np.all((truth >= starts) & (truth < starts + sizes))
    return X, sizes, starts, truth


def loss_gradient(weights, X, sizes, starts, truth):
    scores = X @ weights
    maximum = np.maximum.reduceat(scores, starts)
    exp = np.exp(scores - np.repeat(maximum, sizes))
    denominator = np.add.reduceat(exp, starts)
    loss = np.mean(np.log(denominator) + maximum - scores[truth]) + .005 * (weights @ weights)
    probs = exp / np.repeat(denominator, sizes)
    probs[truth] -= 1
    return loss, X.T @ probs / len(sizes) + .01 * weights


def fit(groups, columns):
    """L-BFGS two-loop recursion with Armijo backtracking for the regularized convex loss."""
    data = pack(groups, columns)
    w = np.zeros(columns)
    f, g = loss_gradient(w, *data)
    start_loss = float(f)
    direction = np.linspace(-1, 1, len(w))
    eps = 1e-5
    finite = (loss_gradient(w + eps * direction, *data)[0]
              - loss_gradient(w - eps * direction, *data)[0]) / (2 * eps)
    assert abs(g @ direction - finite) < 1e-7
    pairs = []
    for iteration in range(250):
        if np.max(abs(g)) <= 1e-8:
            break
        q = g.copy()
        coeff = []
        for s, y, rho in reversed(pairs):
            alpha = rho * (s @ q)
            q -= alpha * y
            coeff.append(alpha)
        r = (pairs[-1][0] @ pairs[-1][1]) / (pairs[-1][1] @ pairs[-1][1]) * q if pairs else q
        for (s, y, rho), alpha in zip(pairs, reversed(coeff)):
            r += s * (alpha - rho * (y @ r))
        d = -r
        slope = g @ d
        assert slope < 0
        step = 1.0
        for _ in range(50):
            w_new = w + step * d
            f_new, g_new = loss_gradient(w_new, *data)
            if f_new <= f + 1e-4 * step * slope + 1e-15:
                break
            step *= .5
        else:
            raise RuntimeError("no descent step")
        s, y = w_new - w, g_new - g
        curvature = s @ y
        if curvature > 1e-18:
            pairs.append((s, y, 1 / curvature))
            pairs = pairs[-10:]
        w, g, f = w_new, g_new, f_new
    else:
        raise RuntimeError("L-BFGS failed to converge")
    return w, dict(train_intervals=len(groups), iterations=iteration, initial_loss=start_loss,
                   final_loss=float(f), max_abs_gradient=float(np.max(abs(g))))
