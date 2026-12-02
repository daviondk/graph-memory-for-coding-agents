"""Untrained reciprocal-rank fusion on the same nine retained references."""
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
from random import Random
import sys

HERE = Path(__file__).resolve().parent
REG = HERE.parents[1] / "graph_memory_round72" / "registers"
sys.path.insert(0, str(REG))
from forecast import update
from predict import inspect
from roster import read, save


def fuse(registers, eligible):
    votes = {}
    for queue in registers[:3]:
        for pos, p in enumerate(queue, 1):
            votes[p] = votes.get(p, Fraction(0)) + Fraction(1, 60 + pos)
    return [p for p in sorted(votes, key=votes.get, reverse=True) if p in eligible][:3]


def forecast():
    observations = read(REG / "observed-actions.json.gz")
    previous = read(REG / "forecasts.json.gz")
    predictions = []
    for src in read(REG / "sources.json.gz"):
        sid = src["id"]
        nodes, chains, *_ = inspect(src["nodes"])
        old = {}
        ref = {r["node"]: r for r in previous[sid]["forecasts"]}
        assert set(chains) == set(ref)
        for node, chain in sorted(chains.items(), key=lambda item: (len(item[1]), item[0])):
            mem = old[chain[-2]] if len(chain) > 1 else ((), (), (), 0)
            orders = {}
            assert list(map(len, mem[:3])) + [mem[3]] == ref[node]["sizes"]["3"]
            for kind in ("read", "edit"):
                pool = set(mem[0]) | set(mem[2])
                if kind == "read":
                    pool.update(mem[1])
                assert sorted(pool) == ref[node]["by_type"][kind]["pools"]["k3"]
                orders[kind] = fuse(mem, pool)
            predictions.append([sid, node, orders])
            # Only the children get this node's search or observed path.
            old[node] = update(mem, nodes[node]["fs"], observations[sid].get(str(node)), 3)
    return predictions


def metrics(values):
    return dict(n=len(values), hit1=values.count(1), hit3=sum(bool(v) for v in values),
                mrr3=float(sum(Fraction(1, v) for v in values if v)/len(values)))


def grade():
    previous = read(REG / "forecasts.json.gz")
    forecasts = {(sid, node): paths for sid, node, paths in read(HERE / "rrf-orders.json.gz")}
    observations = read(REG / "observed-actions.json.gz")
    scores = defaultdict(list)
    by_task = defaultdict(list)
    for sid, node_data in observations.items():
        ref = {r["node"]: r["by_type"] for r in previous[sid]["forecasts"]}
        for ix, (kind, actual) in node_data.items():
            node = int(ix)
            orders = dict(rrf=forecasts.get((sid, node), {}).get(kind, []))
            for method in ("k3", "lru9", "full"):
                orders[method] = ref[node][kind]["pred"][method] if node in ref else []
            ranks = {}
            for method, paths in orders.items():
                ranks[method] = paths.index(actual)+1 if actual in paths else 0
                scores["all", method].append(ranks[method])
                scores[kind, method].append(ranks[method])
            by_task[sid].append((ranks["k3"], ranks["rrf"]))
    comparisons = {}
    for k in (1, 3):
        blocks, all_d = [], []
        for _, ranks in sorted(by_task.items()):
            d = [int(0 < a <= k)-int(0 < b <= k) for a,b in ranks]
            blocks.append((len(d), sum(d)))
            all_d.extend(d)
        rng = Random(73073)
        draws = []
        for _ in range(10000):
            sample = rng.choices(blocks, k=len(blocks))
            draws.append(sum(b for _, b in sample)/sum(n for n, _ in sample))
        draws.sort()
        comparisons[str(k)] = dict(wins=all_d.count(1), losses=all_d.count(-1),
                                   ties=all_d.count(0), delta=sum(all_d)/len(all_d),
                                   task_bootstrap_95=[draws[249], draws[9749]])
    result = {scope: {method: metrics(vals) for (cat, method), vals in scores.items() if cat == scope}
              for scope in ("all", "read", "edit")}
    return dict(forecasts=len(forecasts), tasks=len(by_task), metrics=result,
                typed_minus_rrf=comparisons, bootstrap_seed=73073, replicates=10000)


if __name__ == "__main__":
    verify = "--verify" in sys.argv
    save(HERE / "rrf-orders.json.gz", forecast(), verify)
    if "--forecast-only" not in sys.argv:
        r = grade()
        save(HERE / "rrf-results.json", r, verify)
        print(r)

