"""Audit disjoint-project confirmation from archived per-task counts and input digests."""
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path

import numpy as np


HERE = Path(__file__).resolve().parent
EXP = HERE.parents[2]


def check(ok, why):
    if not ok:
        raise ValueError(why)


def main():
    report = json.loads((HERE / "results.json").read_bytes())
    rows = json.loads(gzip.decompress((HERE / "task_metrics.json.gz").read_bytes()))
    for file,h in report["input_sha256"].items():
        check(sha256((EXP / file).read_bytes()).hexdigest() == h, file)
    passes = []
    for panel, s in report["panels"].items():
        group = [r for r in rows if r["panel"] == panel]
        check(len(group) == s["sessions"] == len({r["task"] for r in group}), "panel row counts")
        check(dict(sum((Counter(r["counts"]) for r in group), Counter())) ==
              {k:v for k,v in s["counts"].items() if v}, "pooled counters")
        clusters = defaultdict(list)
        for r in group:
            c = Counter(r["counts"])
            if c["targets"]:
                check(c["Blend"] - c["Search"] == c["won_Search"] - c["lost_Search"], "discordances")
                clusters[r["project"]].append((c["won_Search"] - c["lost_Search"]) / c["targets"])
        projects = sorted(clusters)
        sums = np.array([sum(clusters[p]) for p in projects])
        sizes = np.array([len(clusters[p]) for p in projects])
        check((s["primary"]["tasks"],s["primary"]["projects"]) == (sum(sizes),len(projects)), "active units")
        check(abs(sums.sum()/sizes.sum() - s["primary"]["mean"]) < 1e-12, "equal-task estimand")
        draws = np.random.default_rng(860733).integers(len(projects),size=(10000,len(projects)))
        multiplicities = np.array([np.bincount(draw, minlength=len(projects)) for draw in draws])
        quantiles = np.quantile((multiplicities @ sums) / (multiplicities @ sizes), [.025,.975])
        check(np.allclose(quantiles, s["primary"]["ci95"], atol=1e-12, rtol=0), "project interval")
        check(s["supports"] == (quantiles[0] > 0), "panel criterion")
        passes.append(s["supports"])
    check(all(passes) == report["portable"], "conjunction")
    print("Independently verified pooled and equal-task outcomes, paired project bootstrap,",
          len(rows), "session rows and", len(report["input_sha256"]), "input fingerprints.")


if __name__ == "__main__":
    main()
