"""Replay a conventional compressed LRU and the archived graph-memory controls."""

import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import zlib

import numpy as np

from codec import DeflateLRU, FORMATS, HERE, HYBRID, InternPool, decode, formats, previous
from layout import Hybrid
from routes import Client
from server import Server


def gzread(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def test_formats():
    cases = (((3, (0,)),), ((130, (2**52-1, 0, 7)), (2, (7,)), (128, (0, 3))),
             tuple((j, (0,)) for j in reversed(range(140))))
    for case in cases:
        widths = [1] * (1 + max(k for k, _ in case))
        for k, row in case:
            widths[k] = len(row)
        rows = [(k, previous.raw(row)) for k, row in case]
        adapter = InternPool(128)
        adapter.widths = widths
        choices = formats(rows, widths)
        assert tuple(data[0] for data in choices) == tuple(range(5))
        assert min(choices[:2], key=len) == adapter.pack(rows)
        for data in choices:
            assert decode(data, widths) == rows
    assert decode(b"", []) == []


def cold(client):
    restored = DeflateLRU(client.extra)
    restored.widths = list(client.widths)
    restored.cap += sum(min(26, (d*52+7)//8) for d in restored.widths)
    restored.image = client.image
    assert len(restored.image) <= restored.cap == client.cap
    assert restored.unpack() == client.unpack()
    # Metrics are observer counters. No admission or query decision reads them.
    restored.metrics = client.metrics
    return restored


def image(plan):
    return plan.serialize() if isinstance(plan, Hybrid) else plan.image


def run_session(records, reference):
    policies = {"HybridLRU": Hybrid("LRU"), "InternPool": InternPool(128), "DeflateLRU": DeflateLRU(128)}
    archives = {name: Server("PlusByte" if name == "HybridLRU" else "Fused") for name in policies}
    writers = {name: Client(a.mode) for name, a in archives.items()}
    accounting = {name: Counter() for name in policies}
    format_counts = Counter()
    oracle = []
    opens = answers = 0

    def observe(name, before):
        after = image(policies[name])
        m = accounting[name]
        assert len(after) <= policies[name].cap == 128 + sum(min(26, (52*len(w)+7)//8) for w in oracle)
        if before != after:
            m["final_image_bytes_written"] += len(after)
        m["peak_client"] = max(m["peak_client"], len(after))
        if name == "DeflateLRU":
            decoded = policies[name].unpack()
            assert len({k for k, _ in decoded}) == len(decoded)
            assert all(previous.unraw(body, len(oracle[k])) == oracle[k] for k, body in decoded)
            format_counts[FORMATS[after[0]] if after else "empty"] += 1

    try:
        for i, (words, calls) in enumerate(records):
            row = tuple(words)
            oracle.append(row)
            for name in policies:
                archives[name].write(i, row, writers[name].write(row, replies=True))
                if name == "DeflateLRU":
                    policies[name] = cold(policies[name])
                before = image(policies[name])
                policies[name].write(row)
                observe(name, before)
            for step, q in calls:
                expected = [(k, line) for k, line in enumerate(oracle) if q in line]
                opens += 1
                answers += len(expected)
                for name in policies:
                    if name == "DeflateLRU":
                        policies[name] = cold(policies[name])
                    before = image(policies[name])
                    assert policies[name].read(q, archives[name]) == expected, (step, name)
                    observe(name, before)
        for name, plan in policies.items():
            local = accounting[name]
            physical = archives[name].finish()
            assert plan.metrics["sql"] == physical.get("selects", 0)
            for field in ("sql", "rows", "blob", "all_resident_reads"):
                local[field] = plan.metrics[field]
            local["exchange"] = 16*local["sql"] + 8*local["rows"] + local["blob"]
            local["local_reads"] = opens - local["sql"]
            local["archive_bytes"] = physical["archive_bytes"]
            local["variant_bytes"] = physical.get("variant_blob_bytes", 0)
            assert local["peak_client"] == plan.metrics["peak_client"]
            assert plan.metrics["reads"] == opens
            if name in reference["methods"]:
                for k in ("sql", "rows", "blob", "exchange", "all_resident_reads", "peak_client"):
                    assert local[k] == reference["methods"][name].get(k, 0), (name, k)
    finally:
        for archive in archives.values():
            archive.db.close()
    assert opens == reference["reads"] and answers == reference["answers"]
    return dict(opens=opens, answers=answers, writes=len(oracle), arms=accounting, formats=format_counts)


def summarize(records):
    active = [r for r in records if r["opens"]]
    groups = sorted({r["project"] for r in active})
    ids = [groups.index(r["project"]) for r in active]
    draws = np.random.default_rng(860601).integers(len(groups), size=(10000, len(groups)))
    diff = np.array([(r["arms"]["HybridLRU"]["exchange"] - r["arms"]["DeflateLRU"]["exchange"]) / r["opens"]
                     for r in active])
    rep = np.bincount(ids, weights=diff)[draws].sum(axis=1)/np.bincount(ids)[draws].sum(axis=1)
    totals = {}
    for name in ("InternPool", "DeflateLRU", "HybridLRU"):
        m = Counter()
        for r in records:
            m.update(r["arms"][name])
        m["peak_client"] = max(r["arms"][name].get("peak_client", 0) for r in records)
        totals[name] = dict(m)
    freq = Counter()
    for r in records:
        freq.update(r["formats"])
    return dict(sessions=len(records), active=len(active), projects=len(groups),
                opens=sum(r["opens"] for r in records), answers=sum(r["answers"] for r in records),
                formats=freq, totals=totals, difference=float(diff.mean()),
                project_interval=np.quantile(rep, [.025, .975]).tolist(),
                wins=int(sum(diff < 0)), ties=int(sum(diff == 0)), losses=int(sum(diff > 0)))


def execute():
    test_formats()
    catalog = gzread(HYBRID / "catalog.json.gz")["selected"]
    original = gzread(HYBRID / "task_metrics.json.gz")
    ledger = {}
    for sid, records in sorted(gzread(HYBRID / "inputs.json.gz").items()):
        v = catalog[sid]
        if v["run"] not in (2, 3) or v["prior_project"]:
            continue
        key = f"Spring{v['run']}/{sid}"
        row = run_session(records, original[key])
        ledger[key] = dict(run=v["run"], project=v["project"], task=v["task"], **row)
    result = {f"Spring{run}": summarize([r for r in ledger.values() if r["run"] == run]) for run in (2, 3)}
    result["zlib"] = zlib.ZLIB_RUNTIME_VERSION
    return ledger, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    ledger, results = execute()
    for name, data in (("task_metrics.json.gz", ledger), ("results.json", results)):
        target = HERE / name
        if args.verify:
            previous_data = gzread(target) if target.suffix == ".gz" else json.loads(target.read_bytes())
            assert previous_data == data, name
        else:
            body = json.dumps(data, sort_keys=True, indent=None if target.suffix == ".gz" else 2).encode() + b"\n"
            with target.open("xb") as f:
                f.write(gzip.compress(body, mtime=0) if target.suffix == ".gz" else body)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
