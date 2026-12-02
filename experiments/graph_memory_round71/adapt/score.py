"""Score immutable forecasts and pair the adaptive rule with its fixed timing gate."""
from collections import Counter, defaultdict
from random import Random
import sys
from forecast import HERE, panels, predict
from grade import percentile


def summarize(rows):
    if not rows:
        return {"n": 0}
    methods = {}
    for method in rows[0]["ranks"]:
        r = [row["ranks"][method] for row in rows]
        metrics = {f"hit{k}": sum(0 < v <= k for v in r) for k in (1, 3, 5)}
        metrics["mrr"] = sum(1/x for x in r if x)/len(r)
        methods[method] = metrics
    by_project = defaultdict(list)
    for row in rows:
        d = int(0 < row["ranks"]["adaptive"] <= 3) - int(0 < row["ranks"]["gate"] <= 3)
        by_project[row["repo"]].append(d)
    blocks = [(sum(vals), len(vals)) for _, vals in sorted(by_project.items())]
    rng = Random(71031)
    boot = []
    for _ in range(2000):
        sampled = rng.choices(blocks, k=len(blocks))
        boot.append(sum(d for d,_ in sampled)/sum(n for _,n in sampled))
    boot.sort()
    deltas = Counter(delta for vals in by_project.values() for delta in vals)
    return dict(n=len(rows), sessions=len({r["sid"] for r in rows}), projects=len(blocks), metrics=methods,
                adaptive_overrides=sum(r["rules"]["adaptive"] != r["z"] for r in rows),
                experts_different_sets=sum(r["different"] for r in rows),
                wins=deltas[1], losses=deltas[-1], ties=deltas[0],
                rd=(deltas[1]-deltas[-1])/len(rows), interval=[percentile(boot,.025),percentile(boot,.975)])


def grade():
    summaries, per_read = {}, {}
    for name, bank in panels():
        predictions = predict.read(HERE/(name+".json.gz"))
        rows = []
        counts = Counter()
        for sid, ep in bank.items():
            for s, _, path, ok in ep["reads"]:
                r = predictions[sid][str(s)]
                if not ok or path is None:
                    counts["unsuccessful_or_unknown"] += 1
                elif "exclude" in r:
                    counts[r["exclude"]] += 1
                elif path == r["current"]:
                    counts["same_file"] += 1
                else:
                    orders = r["orders"]
                    ranks = {k: order.index(path)+1 if path in order else 0 for k, order in orders.items()}
                    different = set(orders["read_first"][:3]) != set(orders["search_first"][:3])
                    rows.append(dict(sid=sid, step=s, unit=ep["unit"], repo=ep["repo"], target=path,
                                     z=r["z"], rules=r["rules"], different=different, ranks=ranks))
                    counts["evaluated"] += 1
        summaries[name] = dict(counts=counts, all=summarize(rows),
                               by_search={str(z):summarize([r for r in rows if r["z"]==z]) for z in (0,1)})
        per_read[name] = rows
    return summaries, per_read


if __name__ == "__main__":
    verify = "--verify" in sys.argv
    results, rows = grade()
    predict.save(HERE/"results.json", results, verify)
    predict.save(HERE/"per-read.json.gz", rows, verify)
    for name, result in results.items():
        s = result["all"]
        print(name, s["n"], {k:v["hit3"] for k,v in s["metrics"].items()}, s["wins"], s["losses"], s["interval"])
