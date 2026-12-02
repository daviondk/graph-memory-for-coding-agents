"""Exact descriptive random-selection control after the fixed-selector experiment."""
import argparse
from fractions import Fraction
from itertools import combinations
import json
from math import comb
from pathlib import Path

HERE = Path(__file__).resolve().parent


def compute():
    rows = json.loads((HERE / "per-task.json").read_bytes())
    expected_hits = Fraction()
    expected_files = Fraction()
    fractional = 0
    compared = 0
    for row in rows:
        head = int(row["head_hit"])
        tail = max(0, row["pool"] - 1)
        good = row["pool_gold"] - head
        k = min(2, tail)
        assert 0 <= good <= tail
        no_hits = Fraction(comb(tail - good, k), comb(tail, k))
        chance = 1 - (1 - head) * no_hits
        matches = head + (Fraction(k * good, tail) if tail else 0)
        expected_hits += chance
        expected_files += matches
        fractional += 0 < chance < 1

        # Given the counts, permuting good and bad paths leaves both statistics invariant.
        samples = list(combinations(range(tail), k))
        counts = [head + sum(i < good for i in sample) for sample in samples]
        assert Fraction(sum(v > 0 for v in counts), len(counts)) == chance
        assert Fraction(sum(counts), len(counts)) == matches
        compared += len(samples)
    return {
        "targets": len(rows), "assignments": compared, "fractional_hit_probability": fractional,
        "expected_hits": str(expected_hits), "expected_files": str(expected_files),
        "fill_hits": sum(row["m"]["fill"]["hit"] for row in rows),
        "fill_files": sum(row["m"]["fill"]["found"] for row in rows),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    output = compute()
    path = HERE / "random-control.json"
    data = (json.dumps(output, sort_keys=True, indent=2) + "\n").encode()
    if args.verify:
        assert data == path.read_bytes()
    else:
        path.write_bytes(data)
    print(output)
