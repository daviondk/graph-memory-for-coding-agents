"""Replay fixed routes with historical outcomes. No new retrieval service calls."""
import math
import random
from collections import Counter
from statistics import mean

from budget_io import check_sources, common, read, store
from route import check_seal


def paired(table, left, right, intervals):
    diffs = [(r["component"], r[left][0] - r[right][0]) for r in table]
    count = Counter(d for _, d in diffs)
    result = {"wins": count[1], "losses": count[-1], "ties": count[0],
              "delta": (count[1] - count[-1]) / len(diffs)}
    if intervals:
        grouped, sizes = Counter(), Counter()
        for g, d in diffs:
            grouped[g] += d
            sizes[g] += 1
        groups = sorted(sizes)
        n = len(groups)
        extras = [(j, sizes[g]-1) for j, g in enumerate(groups) if sizes[g] > 1]
        changes = [(j, grouped[g]) for j, g in enumerate(groups) if grouped[g]]
        rng = random.Random(831002)
        vals = []
        for _ in range(10000):
            sample = [0] * n
            for j in rng.choices(range(n), k=n):
                sample[j] += 1
            vals.append(sum(sample[j]*v for j, v in changes) / (n + sum(sample[j]*v for j, v in extras)))
        vals.sort()
        result["ci95"] = [vals[249], vals[9749]]
    return result


def random_null(effects, m, observed):
    signed = Counter(effects)
    positive, negative, ties = signed[1], signed[-1], signed[0]
    n = len(effects)
    den = math.comb(n, m)
    ge = 0
    for p in range(min(m, positive) + 1):
        for loss in range(min(m-p, negative) + 1):
            t = m - p - loss
            if t <= ties and p-loss >= observed:
                ge += math.comb(positive, p) * math.comb(negative, loss) * math.comb(ties, t)
    return {"gains_available": positive, "losses_available": negative, "ties_available": ties,
            "uniform_mean_increment": m * (positive-negative) / n,
            "uniform_p_at_least_agreement": ge / den,
            "max_increment": min(m, positive)-max(0, m-positive-ties)}


def outcome(gold, slate):
    count = len(set(slate) & set(gold))
    return (int(count == len(gold)), int(count > 0), count / len(gold))


def evaluate():
    check_seal()
    check_sources()
    labels, pred = common.read("labels.json.gz"), common.read("predictions.json.gz")
    requests, routes = read("requests.json.gz"), read("routes.json.gz")
    results = {}
    for panel, batches in routes.items():
        results[panel] = {}
        for part, quotas in batches.items():
            results[panel][part] = {}
            ids = requests["batches"][panel][part]
            for quarters, policies in quotas.items():
                m = len(ids) * int(quarters) // 4
                slots = {name: set(decisions) for name, decisions in policies.items()}
                assert all(x <= set(ids) and len(x) == m for x in slots.values())
                slots.update({"AlwaysOpen": set(), "AlwaysPapr": set(ids)})
                table, effects = [], []
                for i in ids:
                    lab = labels[i]
                    if lab["abs"]:
                        effects.append(0)
                        continue
                    assert lab["split"] == part
                    arms = pred[i]["3"]["arms"]
                    local = outcome(lab["declared"], arms["Open"])
                    remote = outcome(lab["declared"], arms["Papr"])
                    effects.append(remote[0] - local[0])
                    table.append({"id": i, "component": lab["component"],
                                  **{name: remote if i in chosen else local for name, chosen in slots.items()}})
                methods = {}
                scored = {r["id"] for r in table}
                for name, chosen in slots.items():
                    a, b, f = zip(*(r[name] for r in table))
                    methods[name] = {"calls": len(chosen), "calls_without_answer": len(chosen - scored),
                                     "all": sum(a), "any": sum(b), "mean_fraction": mean(f)}
                delta = methods["Agreement"]["all"] - methods["AlwaysOpen"]["all"]
                null = random_null(effects, m, delta)
                res = {"requests": len(ids), "n_scored": len(table), "quota": m, "methods": methods,
                       "agreement_minus": {c: paired(table, "Agreement", c, quarters == "2")
                                           for c in ("QuotaHash", "Single", "AlwaysOpen", "AlwaysPapr")},
                       "random": null, "overlap_agreement_hash": len(slots["Agreement"] & slots["QuotaHash"]),
                       "overlap_agreement_single": len(slots["Agreement"] & slots["Single"])}
                results[panel][part][quarters] = res
    return results


if __name__ == "__main__":
    args = common.arguments()
    result = evaluate()
    store("results.json", result, args.verify)
    p = result["answerable"]["test"]["2"]
    print("Held-out 50% budget", p["methods"], p["agreement_minus"]["QuotaHash"])

