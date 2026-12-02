"""Evaluate strictly prospective decisions to show optional graph-memory hints."""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path

import numpy as np


HERE = Path(__file__).resolve().parent
CLOCK = HERE.parents[1] / "graph_memory_round86" / "adaptive_read" / "correction"
METHODS = ("Latest", "Search", "Slot", "Graph", "Oracle")
PRICES = (0.02, 0.05, 0.10)
TRAIN = "Spring0"


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def suggestions(prefix):
    """Fixed order of up to four additional slots, with only observable features."""
    latest = prefix[-1]
    room = 5 - len(latest)
    if room <= 0:
        return []
    previous_count = Counter(f for row in prefix[:-1] for f in row)
    seen = set(latest)
    items = []
    for lag, row in enumerate(reversed(prefix[:-1]), start=1):
        for f in row:
            if f in seen:
                continue
            seen.add(f)
            items.append((f, (len(items) + 1, int(lag == 1), int(previous_count[f] >= 2))))
            if len(items) == room:
                return items
    return items


def make_events(searches, opens):
    ticks = [t for t, _ in searches]
    starts = [s for s, _, _ in opens]
    assert ticks == sorted(set(ticks)) and starts == sorted(set(starts))
    assert not set(starts).intersection(ticks)
    prefix = []
    events = []
    for index, (t, latest) in enumerate(searches):
        assert len(set(latest)) == len(latest) and 1 <= len(latest) <= 20
        prefix.append(latest)
        candidates = suggestions(prefix)
        next_start = bisect_right(starts, t)
        end = ticks[index + 1] if index + 1 < len(ticks) else float("inf")
        label = opens[next_start][2] if next_start < len(opens) and starts[next_start] < end else None
        events.append((label is not None, label in latest[:5], [(key, f == label) for f, key in candidates]))
    return events


def fit(train_sessions):
    slots, cells = defaultdict(Counter), defaultdict(Counter)
    for events in train_sessions:
        for _, _, candidates in events:
            for key, hit in candidates:
                for counts in (slots[key[0]], cells[key]):
                    counts.update(n=1, hits=int(hit))
    pslot, pgraph = {}, {}
    for slot in range(1, 5):
        row = slots[slot]
        pslot[slot] = (row["hits"] + 1) / (row["n"] + 2)
        for close in (0, 1):
            for repeated in (0, 1):
                key = (slot, close, repeated)
                cell = cells[key]
                pgraph[key] = (cell["hits"] + 24 * pslot[slot]) / (cell["n"] + 24)
    return pslot, pgraph


def decisions(hit, slot, graph, price):
    return {"Latest": False, "Search": True, "Slot": slot > price, "Graph": graph > price, "Oracle": hit}


def score(events, pslot, pgraph):
    rows = {str(c): {m: {"show": 0, "gain": 0} for m in METHODS} for c in PRICES}
    total = Counter()
    brier = dict(Slot=0.0, Graph=0.0)
    for target, latest_hit, candidates in events:
        total.update(searches=1, targets=int(target), latest=int(latest_hit), opportunities=len(candidates))
        assert int(latest_hit) + sum(hit for _, hit in candidates) <= int(target)
        for key, hit in candidates:
            slot, graph = pslot[key[0]], pgraph[key]
            brier["Slot"] += (slot - hit) ** 2
            brier["Graph"] += (graph - hit) ** 2
            for price in PRICES:
                for name, keep in decisions(hit, slot, graph, price).items():
                    row = rows[str(price)][name]
                    row["show"] += int(keep)
                    row["gain"] += int(keep and hit)
    return dict(counts=dict(total), costs=rows, squared_error=brier)


def summarize(rows, price):
    active = [r for r in rows if r["counts"].get("searches", 0)]
    groups = sorted({r["project"] for r in active})
    ids = np.array([groups.index(r["project"]) for r in active])
    rng = np.random.default_rng(870501)
    draws = rng.integers(len(groups), size=(10000, len(groups)))
    counts = sum((Counter(r["counts"]) for r in rows), Counter())
    brier = {m: sum(r["squared_error"][m] for r in rows) / counts["opportunities"] for m in ("Slot", "Graph")}
    methods = {}
    utilities = {}
    for m in METHODS:
        receipts = [r["costs"][str(price)][m] for r in active]
        utilities[m] = np.asarray([100 * (rc["gain"] - price * rc["show"]) / r["counts"]["searches"]
                                   for rc, r in zip(receipts, active)])
        extra = sum(rc["gain"] for rc in receipts)
        freq = sum(rc["show"] for rc in receipts)
        methods[m] = dict(extra_hits=extra, hits=counts.get("latest", 0) + extra, shown=freq,
                          mean_utility=float(utilities[m].mean()))
    contrasts = {}
    for comparator in ("Slot", "Search", "Latest", "Oracle"):
        delta = utilities["Graph"] - utilities[comparator]
        samples = np.bincount(ids, weights=delta)[draws].sum(1) / np.bincount(ids)[draws].sum(1)
        contrasts[comparator] = dict(mean=float(delta.mean()), ci95=np.quantile(samples, [.025, .975]).tolist(),
                                     sessions_better=int(sum(delta > 0)), sessions_worse=int(sum(delta < 0)))
    return dict(sessions=len(rows), active=len(active), projects=len(groups), counts=dict(counts),
                methods=methods, graph_minus=contrasts, brier=brier)


def evaluate():
    raw = read(CLOCK / "native.json.gz")
    info = read(CLOCK / "task_metrics.json.gz")
    assert set(raw) == set(info)
    events = {sid: make_events(*raw[sid]) for sid in sorted(raw)}
    pslot, pgraph = fit(events[sid] for sid in events if info[sid]["panel"] == TRAIN)
    task_rows = {}
    for sid, ev in events.items():
        labels = info[sid]
        result = score(ev, pslot, pgraph)
        row = result["counts"]
        ref = labels["layers"]["native"]
        for key, name in (("Latest", "latest"), ("targets", "targets"), ("forecasts", "searches")):
            assert ref.get(key, 0) == row.get(name, 0), (sid, key)
        n_all = result["costs"]["0.05"]["Search"]["gain"] + row.get("latest", 0)
        assert n_all == ref.get("Search", 0), sid
        task_rows[sid] = {k: labels[k] for k in ("project", "task", "panel")} | result
    project = {r["project"] for r in task_rows.values() if r["panel"] == TRAIN}
    tasks = {r["task"] for r in task_rows.values() if r["panel"] == TRAIN}
    for r in task_rows.values():
        if r["panel"].startswith("July"):
            assert r["project"] not in project and r["task"] not in tasks
    summary = {}
    for panel in sorted({r["panel"] for r in task_rows.values()}):
        panel_rows = [r for r in task_rows.values() if r["panel"] == panel]
        summary[panel] = {str(price): summarize(panel_rows, price) for price in PRICES}
    model = dict(slot=pslot, graph={",".join(map(str, k)): v for k, v in pgraph.items()})
    return {"results.json": {"model": model, "panels": summary},
            "tasks.json.gz": task_rows, "candidates.json.gz": events}


def encode(name, data):
    raw = (json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()
    return gzip.compress(raw, mtime=0) if name.endswith(".gz") else raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    for name, data in evaluate().items():
        path = HERE / name
        payload = encode(name, data)
        if args.collect:
            with path.open("xb") as f:
                f.write(payload)
        else:
            assert json.loads(gzip.decompress(payload) if name.endswith(".gz") else payload) == (
                read(path) if name.endswith(".gz") else json.loads(path.read_bytes()))
        print(name, path.stat().st_size, sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
