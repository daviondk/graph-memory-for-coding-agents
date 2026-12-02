"""Verify the frozen batch replay without the original corpus or external services."""
from collections import Counter
import math
import subprocess
import sys

from budget_io import HERE, common, read


def literal():
    batches = read("requests.json.gz")
    routes, results = read("routes.json.gz"), read("results.json")
    labels, outputs = common.read("labels.json.gz"), common.read("predictions.json.gz")
    for x in batches["local"]:
        if set(x) != {"id", "tie", "open", "Flat", "Exhaustive", "Stella"}:
            raise ValueError("unexpected local routing input")
    assert set(map(int, read("dev_gain.json.gz"))) == set(batches["batches"]["answerable"]["dev"])
    cells = 0
    for panel, parts in routes.items():
        for part, quotas in parts.items():
            batch = batches["batches"][panel][part]
            for q, mtd in quotas.items():
                res = results[panel][part][q]
                m = res["quota"]
                effects = Counter()
                for i in batch:
                    if labels[i]["abs"]:
                        effects[0] += 1
                        continue
                    gold = labels[i]["declared"]
                    arms = outputs[i]["3"]["arms"]
                    hits = [all(g in arms[a] for g in gold) for a in ("Open", "Papr")]
                    effects[hits[1] - hits[0]] += 1
                dist = Counter()
                for a in range(min(m, effects[-1]) + 1):
                    for z in range(max(0, m-a-effects[1]), min(m-a, effects[0]) + 1):
                        b = m-a-z
                        dist[b-a] += math.comb(effects[-1], a)*math.comb(effects[0], z)*math.comb(effects[1], b)
                total = math.comb(len(batch), m)
                assert sum(dist.values()) == total
                d = res["methods"]["Agreement"]["all"] - res["methods"]["AlwaysOpen"]["all"]
                assert sum(n for x, n in dist.items() if x >= d)/total == res["random"]["uniform_p_at_least_agreement"]
                assert max(dist) == res["random"]["max_increment"]
                for name, selected in mtd.items():
                    assert len(selected) == len(set(selected)) == m
                    answerable = [i for i in batch if not labels[i]["abs"]]
                    all_hit = any_hit = 0
                    for i in answerable:
                        slate = outputs[i]["3"]["arms"]["Papr" if i in selected else "Open"]
                        covered = [g in slate for g in labels[i]["declared"]]
                        all_hit += all(covered)
                        any_hit += any(covered)
                        cells += 1
                    assert (all_hit, any_hit) == (res["methods"][name]["all"], res["methods"][name]["any"])
    return cells


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O so integrity checks are enabled")
    for script in ("prepare.py", "route.py", "grade.py"):
        subprocess.run([sys.executable, "-B", str(HERE / script), "--verify"], check=True)
    print("Independently checked", literal(), "batch policy outcomes and twelve exact quota null distributions")

