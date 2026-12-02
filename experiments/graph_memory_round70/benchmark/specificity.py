"""Post hoc depth- and activity-matched placebo for disappearing names, exact per query."""
import itertools
from collections import Counter
from fractions import Fraction
from math import prod
from common import HERE, read, save
from grade import paired


def mean_hit(row, relevant):
    base = row["baseline"]
    n = len(base)
    eligible = [i for i,c in enumerate(base) if row["scores"][c]["unsigned"]]
    keys = [prod((Fraction(2 * (row["pool"] + 1), 2 * df + 1) for df in row["scores"][c]["negative"]),start=1) for c in base]
    supported = sorted((i for i in eligible if keys[i]>1), key=lambda i:(-keys[i],i))
    ranks = {i:j for j,i in enumerate(supported,1)}
    # Permute distinct evidence ranks, including repeated zeros, conditional on observed bins.
    groups = []
    for lo,hi in ((0,3),(3,6),(6,10)):
        ix = [i for i in eligible if lo <= i < hi]
        groups.append((ix, sorted(set(itertools.permutations([ranks.get(i,0) for i in ix])))))
    hits = Counter()
    combinations = 0
    common_denom = 27720 # lcm(3..12)
    native = [2 * common_denom // (3+i) for i in range(n)]
    gold = {i for i,c in enumerate(base) if c in relevant}
    for chunks in itertools.product(*(choices for positions, choices in groups)):
        score = native.copy()
        for (positions,_), choice in zip(groups,chunks):
            for i,rank in zip(positions,choice):
                if rank:
                    score[i] += common_denom // (2+rank)
        order = sorted(range(n),key=lambda i:-score[i])
        combinations += 1
        for k in (1,3,5):
            hits[k] += bool(gold.intersection(order[:k]))
    return combinations, {k:hits[k]/combinations for k in (1,3,5)}


if __name__ == "__main__":
    data = read(HERE / "overlaps.json.gz")
    preds = read(HERE / "predictions.json.gz")
    truth = read(HERE / "labels.json.gz")["targets"]
    result = {}
    for panel in ("lite","earlier_prs"):
        groups, gains, expected, total, nontrivial = [], {k:[] for k in (1,3,5)}, Counter(), 0, 0
        for row,pred in zip(data,preds):
            if row["panel"] != panel:
                continue
            assert row["target"] == pred["target"]
            gold = set(truth[row["target"]]["eligible"])
            size, placebo = mean_hit(row,gold)
            total += size
            nontrivial += size > 1
            groups.append(row["repo"])
            for k,rate in placebo.items():
                expected[k] += rate
                gains[k].append(int(bool(set(pred["arms"]["negative"][:k]) & gold))-rate)
        comparisons = {k: paired(d,groups) for k,d in gains.items()}
        result[panel] = dict(enumerated_states=total, nontrivial_rows=nontrivial, placebo_expected_hits=dict(expected), observed_minus_placebo=comparisons)
    save(HERE / "specificity.json",result)
