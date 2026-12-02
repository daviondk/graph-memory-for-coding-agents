"""Rank already-sealed evidence without relevance labels."""
import math
from fractions import Fraction
from common import FIELDS, HERE, hashes, read, save


def policy(baseline, evidence, n, field):
    values = {c: math.fsum(math.log((n + 1) / (df + .5)) for df in evidence[c][field]) for c in baseline}
    pos = sorted((c for c in baseline if values[c] > 0), key=lambda c: -values[c])
    bonus = {c: Fraction(1, 2 + i) for i, c in enumerate(pos, 1)}
    scored = {c: Fraction(2, 2 + i) + bonus.get(c, 0) for i, c in enumerate(baseline, 1)}
    return sorted(baseline, key=lambda c: -scored[c])


def predict(row):
    base = row["baseline"]
    arms = {"base": base, **row["comparators"]}
    for field in FIELDS:
        arms[field] = policy(base, row["scores"], row["pool"], field)
    if "reader" in row:
        reader = [row["reader"]] + [c for c in base[:5] if c != row["reader"]]
        arms["reader"] = reader
        for field in FIELDS:
            arms["reader_" + field] = policy(reader, row["scores"], row["pool"], field)
    return dict(target=row["target"], repo=row["repo"], panel=row["panel"], arms=arms)


if __name__ == "__main__":
    save(HERE / "predictions.json.gz", [predict(r) for r in read(HERE / "overlaps.json.gz")])
    files = ("common.py", "prepare.py", "predict.py", "PROTOCOL_RU.md", "overlaps.json.gz", "predictions.json.gz", "source.json")
    save(HERE / "prediction-seal.json", hashes(files))
