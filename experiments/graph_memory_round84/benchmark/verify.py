"""Reproduce the two stages and validate the claimed ceilings by explicit one-slot search."""
from collections import Counter
import json

from common import load, prior_bytes
from grade import grade
from predict import predictions, seal
from project_dev import project


def verify():
    if not __debug__:
        raise ValueError("Run without -O so the exact checks execute")
    assert project() == load("train.json.gz") and seal() == load("seal.json")
    fit, outputs = predictions()
    assert fit == load("fit.json") and outputs == load("predictions.json.gz")
    result = grade()
    assert result == load("results.json")
    labels = json.loads(prior_bytes("labels.json.gz"))
    for k in (3, 5):
        counts = {name: Counter() for name in ("test", "dev", "all")}
        for label, row in zip(labels, outputs[str(k)]):
            if label["abs"]:
                continue
            gold = set(label["declared"])
            p = row["arms"]["Papr"]
            original = gold <= set(p)
            def best(slots, candidates):
                return original or any(gold <= set(p[:i] + [new] + p[i+1:])
                                       for i in slots for new in candidates)
            answers = dict(budget=len(gold) <= k, baseline=original,
                           proposed_pair=original or gold <= set(row["arms"]["Forced"]),
                           protected_local=best(range(1, k), row["outside"]),
                           any_one=best(range(k), gold - set(p)))
            for name in (label["split"], "all"):
                counts[name].update(answers)
        for name, ctr in counts.items():
            assert ctr == result[str(k)][name]["ceilings"]
    assert result["3"]["test"]["totals"]["Hybrid"]["all"] == 314
    assert result["3"]["test"]["totals"]["Gate3"]["all"] == 310
    assert result["3"]["test"]["ceilings"]["proposed_pair"] == 316
    print("Verified dev isolation, sealed 500-question slates, paired intervals, and literal oracle enumeration.")


if __name__ == "__main__":
    verify()
