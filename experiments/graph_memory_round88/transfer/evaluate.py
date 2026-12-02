"""Replay the released rankers on independent serialized author trajectories."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import gzip
import importlib.util
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
R87 = EXP / "graph_memory_round87"
spec = importlib.util.spec_from_file_location("r87_external_score", R87 / "cross_agent/evaluate.py")
r87 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r87)
PANELS = ("Terra", "Kimi", "Claude0", "Claude1", "Claude2")
METRICS = ("hit1", "hit3", "hit5", "mrr5")
ARMS = ("Search", "Static", "Flat", "Graph", "Oracle")
SEED = 870601


def score(rank):
    return np.array([rank == 1, 0 < rank <= 3, rank > 0, 1 / rank if rank else 0], dtype=float)


def panel_report(eps, rows, forecasts):
    grouped = defaultdict(list)
    for sid, events in forecasts.items():
        if events:
            grouped[rows[sid]["project"]].extend(e["ranks"] for e in events)
    targets = sum(len(x) for x in grouped.values())
    result = dict(sessions=len(rows), active=sum(bool(v) for v in forecasts.values()), clusters=len(grouped),
                  eligible_clusters=len({r["project"] for r in rows.values()}),
                  complete_reads=sum(sum(bool(ok and e is not None and f is not None) for s, e, ok, f in v["reads"])
                                     for v in eps.values()), searches=sum(v["searches"] for v in rows.values()),
                  targets=targets, no_target=sum(v["searches"] - v["targets"] for v in rows.values()),
                  visible=sum(e["Oracle"] > 0 for group in grouped.values() for e in group))
    if not targets:
        return result
    groups = sorted(grouped)
    rates, micro = {}, {}
    for arm in ARMS:
        counts = [sum((score(e[arm]) for e in grouped[g]), np.zeros(len(METRICS))) for g in groups]
        rates[arm] = np.array([n / len(grouped[g]) for n, g in zip(counts, groups)])
        micro[arm] = dict(zip(METRICS, (sum(counts) / targets).tolist()))
    comparisons = {}
    draws = np.random.default_rng(SEED).integers(len(groups), size=(10000, len(groups)))
    for arm in ("Search", "Static", "Graph"):
        delta = rates["Flat"] - rates[arm]
        ci = np.quantile(delta[draws].mean(axis=1), [.025, .975], axis=0).T.tolist() if len(groups) > 1 else [None] * len(METRICS)
        for j, metric in enumerate(METRICS):
            wins, losses = 0, 0
            for group in grouped.values():
                for e in group:
                    diff = score(e["Flat"])[j] - score(e[arm])[j]
                    wins += int(diff > 0)
                    losses += int(diff < 0)
            comparisons[arm + "_" + metric] = dict(delta=float(delta[:, j].mean()), ci95=ci[j],
                                                    wins=wins, losses=losses)
    return result | dict(micro=micro, macro={m: dict(zip(METRICS, rates[m].mean(axis=0).tolist())) for m in ARMS},
                         comparisons=comparisons)


def run():
    model = r87.read(R87 / "ranking/results.json")["train"]["fits"]
    learned = {m: np.asarray([model[m]["weights"][k] for k in cols])
               for m, cols in (("Flat", r87.ranker.FLAT), ("Graph", r87.ranker.FLAT + r87.ranker.GRAPH))}
    params = r87.read(R87 / "hints/results.json")["model"]
    slot = {int(k): p for k, p in params["slot"].items()}
    graph = {tuple(map(int, k.split(","))): p for k, p in params["graph"].items()}
    old = r87.read(R87 / "cross_agent/tasks.json.gz")
    train = {s: r for s, r in r87.read(EXP / "graph_memory_round86/adaptive_read/correction/task_metrics.json.gz").items()
             if r["panel"] in r87.ranker.TRAIN}
    results, logs, seen = {}, {}, set()
    for panel in PANELS:
        eps = r87.read(HERE / (panel + ".json.gz"))
        assert not set(eps) & (set(old) | set(train) | seen)
        seen.update(eps)
        rows, forecasts = {}, {}
        for sid, ep in sorted(eps.items()):
            rows[sid], forecasts[sid] = r87.evaluate_session(ep, learned, slot, graph)
            assert all(a["cut"] < a["target_start"] for a in forecasts[sid])
            logs[sid] = dict(panel=panel, task=ep["task"], cluster=ep["project"], events=forecasts[sid])
        sr = panel_report(eps, rows, forecasts)
        overlaps = {}
        if panel.startswith("Claude"):
            for g, ref in (("training", train), ("R87_Claude34", old)):
                for key in ("project", "task"):
                    overlaps[g + "_" + key] = len({v[key] for v in eps.values()} & {v[key] for v in ref.values()})
        else:
            overlaps["project_training"] = None
            overlaps["task_namespace"] = "Independent Hard12 author IDs; no source repository identifiers"
        results[panel] = sr | dict(overlaps=overlaps)
    return results, logs


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    args = cli.add_mutually_exclusive_group(required=True)
    args.add_argument("--collect", action="store_true")
    args.add_argument("--verify", action="store_true")
    a = cli.parse_args()
    outputs = run()
    for name, value in zip(("results.json", "forecasts.json.gz"), outputs):
        data = (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
        path = HERE / name
        if a.collect:
            with path.open("xb") as f:
                f.write(gzip.compress(data, mtime=0) if name.endswith(".gz") else data)
        else:
            assert r87.read(path) == value, name
        print(name, path.stat().st_size, sha256(path.read_bytes()).hexdigest())
