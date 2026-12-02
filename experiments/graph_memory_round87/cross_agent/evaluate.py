"""Cross-agent transfer using frozen Cursor weights and native Claude Code clocks."""
import argparse
from bisect import bisect_left
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np


HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
EXP = ROUND.parent
sys.path.insert(0, str(ROUND / "ranking"))
import importlib.util
spec = importlib.util.spec_from_file_location("rank_study", ROUND / "ranking/study.py")
ranker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ranker)
sys.path.insert(0, str(EXP / "graph_memory_round86/adaptive_read"))
spec = importlib.util.spec_from_file_location("receipt_mixture", EXP / "graph_memory_round86/adaptive_read/predict.py")
mixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mixtures)
sys.path.insert(0, str(ROUND / "hints"))
spec = importlib.util.spec_from_file_location("hint_cost", ROUND / "hints/evaluate.py")
hints = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hints)


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def checked(folder, name):
    p = folder / name
    assert sha256(p.read_bytes()).hexdigest() == read(folder / "source.json")["files"][name]
    return read(p)


def evaluate_session(ep, learned, slot_prob, graph_prob):
    searches = [(t, files) for _, t, _, files in ep["search"]]
    opens = [(s, e, f) for s, e, ok, f in ep["reads"] if ok and e is not None and f is not None]
    stamps = [t for t, _ in searches]
    windows = [[row, []] for _, row in searches]
    attempts = [[t, []] for t, _ in searches]
    for s, e, ok, f in ep["reads"]:
        i = bisect_left(stamps, s) - 1
        if i >= 0:
            keep = bool(ok and e is not None and f is not None)
            attempts[i][1].append([s, e, keep])
            if keep:
                windows[i][1].append((s, f))
    mix_res, mix_log = mixtures.simulate(windows, attempts)
    hint_out = hints.score(hints.make_events(searches, opens), slot_prob, graph_prob)
    records = []
    summary = {k: Counter() for k in ("Latest", "Search", "Position", "Flat", "Graph", "Static", "Adaptive", "Oracle")}
    for i, (cut, target, idx, feats, _, pos, width) in enumerate(ranker.forecasts((searches, opens))):
        assert mix_log[i][0] == cut and (target[2]+1 if target else None) == mix_log[i][5]
        if target is None:
            continue
        oracle = int(idx >= 0)
        ranks = dict(Latest=idx+1 if 0 <= idx < min(5, width) else 0,
                     Search=idx+1 if 0 <= idx < 5 else 0, Position=ranker.target_rank(pos, idx), Oracle=oracle)
        for key, w in learned.items():
            ranks[key] = ranker.target_rank(np.argsort(-(feats[:, :len(w)] @ w), kind="stable"), idx)
        for key in ("Static", "Adaptive"):
            selected = mix_log[i][4][mixtures.METHODS.index(key)]
            ranks[key] = selected.index(target[2]+1)+1 if target[2]+1 in selected else 0
        for key, k in ranks.items():
            summary[key].update(hit=int(k > 0), rr60=60//k if k else 0)
        records.append(dict(cut=cut, target_start=target[0], ranks=ranks))
    assert len(records) == mix_res["counts"].get("target", 0) == hint_out["counts"].get("targets", 0)
    for k in ("Search", "Static", "Adaptive"):
        assert summary[k].get("hit", 0) == mix_res["methods"][k].get("hit5", 0)
    assert hint_out["counts"].get("latest", 0) == summary["Latest"].get("hit", 0)
    return dict(targets=len(records), project=ep["project"], task=ep["task"], methods=summary,
                hints=hint_out["costs"]["0.05"], searches=len(searches)), records


def aggregate(rows, forecasts):
    active = [r for r in rows.values() if r["targets"]]
    projects = sorted({r["project"] for r in active})
    ids = [projects.index(r["project"]) for r in active]
    draws = np.random.default_rng(870601).integers(len(projects), size=(10000, len(projects)))
    den = np.bincount(ids)[draws].sum(1)
    methods, contrasts = {}, {}
    for m in active[0]["methods"]:
        comparison = {}
        for label, scale in (("hit", 1), ("rr60", 60)):
            ds = np.asarray([(r["methods"]["Flat"][label]-r["methods"][m][label]) / (r["targets"]*scale)
                             for r in active])
            bs = np.bincount(ids, weights=ds)[draws].sum(1)/den
            comparison[label] = dict(mean=float(ds.mean()), ci95=np.quantile(bs, [.025,.975]).tolist())
        wins = sum(r["ranks"]["Flat"] > 0 and not r["ranks"][m] for rows_ in forecasts.values() for r in rows_)
        losses = sum(not r["ranks"]["Flat"] and r["ranks"][m] > 0 for rows_ in forecasts.values() for r in rows_)
        contrasts[m] = comparison | dict(wins=wins, losses=losses)
        methods[m] = dict(hit=sum(r["methods"][m]["hit"] for r in active),
                          rr60=sum(r["methods"][m]["rr60"] for r in active))
    hints_total = {m: sum((Counter(r["hints"][m]) for r in rows.values()), Counter())
                   for m in hints.METHODS}
    return dict(sessions=len(rows), active=len(active), projects=len(projects), searches=sum(r["searches"] for r in rows.values()),
                targets=sum(r["targets"] for r in active), methods=methods, hints=hints_total, flat_minus=contrasts)


def measure():
    weights = read(ROUND / "ranking/results.json")["train"]["fits"]
    learned = {m: np.asarray([weights[m]["weights"][k] for k in cols])
               for m, cols in (("Flat", ranker.FLAT), ("Graph", ranker.FLAT + ranker.GRAPH))}
    fitted = read(ROUND / "hints/results.json")["model"]
    slot_prob = {int(k): p for k, p in fitted["slot"].items()}
    graph_prob = {tuple(map(int, k.split(","))): p for k, p in fitted["graph"].items()}
    cursor = read(EXP / "graph_memory_round86/adaptive_read/correction/task_metrics.json.gz")
    train = [r for r in cursor.values() if r["panel"] in ranker.TRAIN]
    old = read(EXP / "graph_memory_round86/adaptive_read/task_metrics.json.gz")
    primary = {}
    tasks = {}
    forecasts = {}
    for panel, source in (("Claude3", "next_read_external"), ("Claude4", "next_read_replication")):
        folder = EXP / "graph_memory_round71" / source
        episodes = checked(folder, "episodes.json.gz")
        roster = checked(folder, "roster.json.gz")
        assert set(episodes) == {s for s, r in roster.items() if r["status"] == "included"}
        assert not {r["project"] for r in episodes.values()} & {r["project"] for r in train}
        assert not {r["task"] for r in episodes.values()} & {r["task"] for r in train}
        current, queries = {}, {}
        for sid, ep in sorted(episodes.items()):
            assert sid not in tasks
            current[sid], queries[sid] = evaluate_session(ep, learned, slot_prob, graph_prob)
            if sid in old:
                for m in ("Search", "Static", "Adaptive"):
                    assert current[sid]["methods"][m].get("hit", 0) == old[sid]["methods"][m].get("hit5", 0)
        primary[panel] = aggregate(current, queries)
        tasks.update({sid: val | {"panel": panel} for sid, val in current.items()})
        forecasts.update(queries)
    return {"results.json": primary, "tasks.json.gz": tasks, "forecasts.json.gz": forecasts}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    if not __debug__:
        cli.error("run without -O")
    for name, result in measure().items():
        data = (json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)+"\n").encode()
        path = HERE / name
        if args.collect:
            with path.open("xb") as file:
                file.write(gzip.compress(data, mtime=0) if name.endswith(".gz") else data)
        else:
            assert read(path) == json.loads(data)
        print(name, path.stat().st_size)
