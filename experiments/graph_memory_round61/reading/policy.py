"""Online reading policies. Scoring receives only other-repository outcomes in fit_fold."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction


SKIP, COMPACT, FULL = "skip", "compact", "full"
FORMATS = (COMPACT, FULL)


@dataclass(frozen=True)
class Request:
    ordinal: int
    repo: str
    votes: int
    compact_tokens: int
    full_tokens: int

    def cost(self, action):
        return {SKIP: 0, COMPACT: self.compact_tokens, FULL: self.full_tokens}[action]


def fit_gains(training, hits):
    """Mean paired gain, with six training-mean pseudo-observations in each cell."""
    ids = {r.ordinal for r in training}
    assert ids == set(hits)
    size = Counter(r.votes for r in training)
    tables = {}
    for action in FORMATS:
        sums = Counter()
        for request in training:
            label = hits[request.ordinal]
            sums[request.votes] += label[action] - label[SKIP]
        mean = Fraction(sum(sums.values()), len(training))
        tables[action] = {v: (sums[v] + 6 * mean) / (size[v] + 6) for v in (1, 2, 3)}
    return tables


def choose(request, credit, mode, action, gains):
    affordable = [a for a in FORMATS if 100 * request.cost(a) <= credit]
    if mode == "gain":
        eligible = [a for a in affordable if gains[a][request.votes] > 0]
        if not eligible:
            return SKIP
        def priority(a):
            cost = request.cost(a)
            return gains[a][request.votes] / cost, -cost, a == COMPACT
        return max(eligible, key=priority)
    if mode not in ("gate", "first"):
        raise ValueError(mode)
    if action in affordable and (mode == "first" or request.votes < 3):
        return action
    return SKIP


def stream(requests, budget, mode, action=None, gains=None):
    """Return actions. Allocation at t can inspect only the current request and credit."""
    credit = 0
    schedule = {}
    for r in requests:
        credit += budget * r.full_tokens
        a = choose(r, credit, mode, action, gains)
        credit -= 100 * r.cost(a)
        assert credit >= 0
        schedule[r.ordinal] = a
    return schedule


def fit_fold(other_streams, hits, budget):
    training = [r for s in other_streams for r in s]
    gain = fit_gains(training, hits)
    scores = {}
    for a in FORMATS:
        correct = spend = 0
        for seq in other_streams:
            plan = stream(seq, budget, "gate", a)
            correct += sum(hits[r.ordinal][plan[r.ordinal]] for r in seq)
            spend += sum(r.cost(plan[r.ordinal]) for r in seq)
        scores[a] = (correct, -spend, int(a == COMPACT))
    return gain, max(scores, key=scores.get), scores
