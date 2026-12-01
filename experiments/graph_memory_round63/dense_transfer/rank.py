"""Freeze six exact permutations from target-free inputs."""
from collections import Counter
from fractions import Fraction
import argparse
from prepare import HERE, PROTOCOL_HASH, digest, read, write

METHODS = ("native", "fanout", "count", "rotated", "recent_one", "age")


def order(row, method):
    original = list(range(len(row["paths"])))
    if method == "native":
        return original
    anchors = {i for i, p in enumerate(row["paths"]) if p in row["anchors"]}
    scores = Counter()
    for slots in row["events"]:
        for j, (_, size, indices) in enumerate(slots):
            if method == "fanout":
                weight = Fraction(1, size-1)
            elif method == "count":
                weight = 1
            elif method == "rotated":
                weight = Fraction(1, slots[(j+1) % len(slots)][1]-1)
            elif method == "recent_one":
                weight = Fraction(1, size-1) if j == 0 else 0
            elif method == "age":
                weight = 2 ** (-j/4)
            else:
                raise ValueError(method)
            for i in indices:
                assert i not in anchors
                scores[i] += weight
    candidates = [i for i in original if i not in anchors]
    def fusion(i):
        base = Fraction(1, 8+i+1)
        if scores[i] <= 0:
            return base
        position = 1 + sum(scores[k] > scores[i] for k in candidates)
        return base + Fraction(1, 8+position)
    ranking = iter(sorted(candidates, key=lambda i: -fusion(i)))
    result = [i if i in anchors else next(ranking) for i in original]
    assert set(result) == set(original) and len(result) == len(original)
    return result


def build(inputs):
    return {q: {m: order(row, m) for m in METHODS} for q, row in inputs.items()}


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    assert digest(HERE/"PROTOCOL_RU.md") == PROTOCOL_HASH
    inputs = read(HERE/"inputs.json.gz")
    ranks = build(inputs)
    out = HERE/"ranks.json.gz"
    if args.verify:
        assert read(out) == ranks
    else:
        write(out, ranks)
    seal = dict(protocol=PROTOCOL_HASH, inputs=digest(HERE/"inputs.json.gz"), ranks=digest(out),
                code=digest(HERE/"rank.py"), methods=list(METHODS), tasks=len(inputs))
    if args.verify:
        assert read(HERE/"prediction-seal.json") == seal
    else:
        write(HERE/"prediction-seal.json", seal)
    print(seal)
