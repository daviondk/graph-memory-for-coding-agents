"""Replay each supported capacity on identical R85 sessions and physical SQLite archives."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
HYBRID_DIR = HERE.parents[1] / "graph_memory_round85" / "hybrid"
sys.path.insert(0, str(HYBRID_DIR))
from layout import Hybrid, InternPool
from replay_hybrid import spring_new
from routes import Client
from row_storage import CompleteRows
from server import Server

BUDGETS = (0, 1, 32, 64, 128, 256, 512)
SEED = 860122


def require(condition, message):
    if not condition:
        raise ValueError(message)


def hybrid_at(extra):
    plan = Hybrid("LRU")
    plan.extra = extra
    plan.cap = extra
    return plan


def verify_zero_limit():
    # A one-word row needs 7 bytes. A one-row raw InternPool adds a tag and key.
    # An empty pool plus the sketch needs a single marker before those 7 bytes.
    probe = hybrid_at(0)
    probe.widths = [1]
    probe.cap = 7
    rows = [(0, bytes(7))]
    sizes = [probe.try_layout(rows)[0], probe.try_layout([])[0]]
    require(sizes == [9, 8], "zero-byte format counterexample")
    return {"base": 7, "full_bytes": sizes[0], "all_sketch_bytes": sizes[1]}


class ObservedServer(Server):
    """Independently count output payloads as well as native SELECT trace events."""

    def __init__(self, mode):
        super().__init__(mode)
        self.received = Counter()

    def query(self, q):
        result = super().query(q)
        self.received.update(rows=len(result), blob=sum(len(body) for _, body in result))
        return result


def make_plans():
    plans = {}
    for budget in BUDGETS:
        plans[budget, "InternPool"] = InternPool(budget)
        plans[budget, "PlusBoth"] = CompleteRows("PlusByte", budget)
        if budget:
            plans[budget, "HybridLRU"] = hybrid_at(budget)
    return plans


def current_bytes(plan):
    if isinstance(plan, Hybrid):
        return len(plan.serialize())
    if isinstance(plan, InternPool):
        return len(plan.image)
    return len(plan.directory) + sum(map(len, plan.client.codes))


def replay(records):
    plans = make_plans()
    servers = {mode: ObservedServer(mode) for mode in ("PlusByte", "Fused")}
    writers = {mode: Client(mode) for mode in servers}
    receipts = {key: Counter() for key in plans}
    peaks = {key: 0 for key in plans}
    seen = []
    opens = hits = base = checks = 0

    def check_cap(key, plan):
        size = current_bytes(plan)
        require(size <= plan.metrics["peak_client"] <= base + key[0], f"state exceeds prefix cap {key}")
        peaks[key] = max(peaks[key], size)

    try:
        for i, (words, calls) in enumerate(records):
            row = tuple(words)
            seen.append(row)
            base += min(26, (52 * len(row) + 7) // 8)
            for mode, server in servers.items():
                server.write(i, row, writers[mode].write(row, replies=True))
            for key, plan in plans.items():
                plan.write(row)
                check_cap(key, plan)
                checks += 1
            for step, q in calls:
                expected = [(k, w) for k, w in enumerate(seen) if q in w]
                opens += 1
                hits += len(expected)
                for key, plan in plans.items():
                    server = servers["Fused" if key[1] == "InternPool" else "PlusByte"]
                    selects_before = server.metrics["selects"]
                    rows_before, bytes_before = server.received["rows"], server.received["blob"]
                    require(plan.read(q, server) == expected, f"incorrect ordered answer {key} {step}")
                    receipts[key].update(sql=server.metrics["selects"] - selects_before,
                                         rows=server.received["rows"] - rows_before,
                                         blob=server.received["blob"] - bytes_before)
                    check_cap(key, plan)
                    checks += 1
        for mode, server in servers.items():
            nsql = sum(receipts[key]["sql"] for key in plans if (key[1] == "InternPool") == (mode == "Fused"))
            require(server.finish().get("selects", 0) == nsql, "SQLite trace reconciliation")
    finally:
        for server in servers.values():
            server.db.close()

    data = {}
    for key, plan in plans.items():
        native = receipts[key]
        require(all(native[k] == plan.metrics[k] for k in ("sql", "rows", "blob")), "client/SQLite split")
        require(plan.metrics["reads"] == opens and plan.metrics["peak_client"] >= peaks[key], f"client audit {key}: {opens=} {peaks[key]=} {plan.metrics=}")
        native["exchange"] = 16 * native["sql"] + 8 * native["rows"] + native["blob"]
        native["peak_client"] = plan.metrics["peak_client"]
        data.setdefault(str(key[0]), {})[key[1]] = {k: native[k] for k in ("sql","rows","blob","exchange","peak_client")}
    return dict(reads=opens, answers=hits, writes=len(seen), cap_checks=checks, base_final=base, budgets=data)


def summarize(rows):
    active = [r for r in rows if r["reads"]]
    groups = sorted({r["project"] for r in active})
    ids = [groups.index(r["project"]) for r in active]
    draws = np.random.default_rng(SEED).integers(len(groups), size=(10000, len(groups)))
    counts = np.bincount(ids)[draws].sum(axis=1)
    results = {}
    for budget in map(str, BUDGETS):
        cell = {"methods": {}, "contrasts": {}}
        for name in rows[0]["budgets"][budget]:
            stats = [r["budgets"][budget][name] for r in rows]
            cell["methods"][name] = {
                **{f: sum(s[f] for s in stats) for f in ("sql", "rows", "blob", "exchange")},
                "max_peak_client": max(s["peak_client"] for s in stats),
                "mean_peak_client": sum(s["peak_client"] for s in stats) / len(rows)
            }
        if budget != "0":
            for name in ("InternPool", "PlusBoth"):
                differences = np.array([(r["budgets"][budget]["HybridLRU"]["exchange"] - r["budgets"][budget][name]["exchange"]) / r["reads"] for r in active])
                samples = np.bincount(ids, weights=differences)[draws].sum(axis=1) / counts
                cell["contrasts"][name] = {"mean": float(np.mean(differences)),
                    "ci95": np.quantile(samples, [.025, .975]).tolist(),
                    "lower": int((differences < 0).sum()), "tie": int((differences == 0).sum()),
                    "higher": int((differences > 0).sum())}
        results[budget] = cell
    return dict(sessions=len(rows), active=len(active), projects=len(groups),
                reads=sum(r["reads"] for r in rows), answers=sum(r["answers"] for r in rows),
                writes=sum(r["writes"] for r in rows), prefix_cap_checks=sum(r["cap_checks"] for r in rows),
                budgets=results)


def read(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix == ".gz" else body)


def persist(path, value, verify):
    if verify:
        require(value == read(path), f"archived replay differs: {path.name}")
        return
    indent = None if path.suffix == ".gz" else 2
    body = (json.dumps(value, sort_keys=True, indent=indent, separators=(",", ":" if indent is None else ": ")) + "\n").encode()
    with path.open("xb") as output:
        output.write(gzip.compress(body, mtime=0) if path.suffix == ".gz" else body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--collect", action="store_true")
    modes.add_argument("--verify", action="store_true")
    options = parser.parse_args()
    if not __debug__:
        parser.error("upstream replay checks require Python without -O")
    old = read(HYBRID_DIR / "task_metrics.json.gz")
    ledger = {}
    zero = verify_zero_limit()
    for panel, sid, task, project, new, records in spring_new():
        if not new:
            continue
        key = panel + "/" + sid
        data = replay(records)
        ref = old[key]
        require(data["reads"] == ref["reads"] and data["answers"] == ref["answers"], "R85 workload")
        for arm, metrics in data["budgets"]["128"].items():
            require(all(v == ref["methods"][arm].get(f, 0) for f, v in metrics.items()), "R85 128-byte calibration")
        ledger[key] = dict(panel=panel, task=task, project=project, **data)
    result = {"zero_counterexample": zero, "bootstrap_seed": SEED, "runs": {}}
    for panel in ("Spring2", "Spring3"):
        rows = [r for k,r in sorted(ledger.items()) if r["panel"] == panel]
        require(len(rows) == 99 and len({r["task"] for r in rows}) == len(rows), "panel selection")
        result["runs"][panel] = summarize(rows)
    persist(HERE / "task_metrics.json.gz", ledger, options.verify)
    persist(HERE / "results.json", result, options.verify)
    for panel, summary in result["runs"].items():
        print(panel, summary["reads"], "reads,", summary["prefix_cap_checks"], "prefix state checks")
        for budget, cell in summary["budgets"].items():
            print(budget, {k: v["sql"] for k, v in cell["methods"].items()},
                  {k: round(v["mean"], 3) for k,v in cell["contrasts"].items()})


if __name__ == "__main__":
    main()
