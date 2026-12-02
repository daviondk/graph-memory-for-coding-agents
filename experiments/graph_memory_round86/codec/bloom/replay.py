"""Evaluate the registered Bloom policies from persistent bytes before every operation."""

import argparse
from collections import Counter
import gzip
import json

import numpy as np

from bloom import BloomLRU, HERE, previous
from codec import HYBRID
from routes import Client
from server import Server

SIZES = (8, 16, 32, 64)


def gzread(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def verify_state(state, oracle, size):
    plan = BloomLRU(size, [len(row) for row in oracle], state)
    retained = plan.pool.unpack()
    keys = {k for k, _ in retained}
    assert len(keys) == len(retained)
    assert all(previous.unraw(body, len(oracle[k])) == oracle[k] for k, body in retained)
    missing = {word for k, row in enumerate(oracle) if k not in keys for word in row}
    assert all(plan.may_contain(word) for word in missing)
    assert len(state) <= plan.cap and plan.image() == state


def session(records, size, frozen):
    plan = BloomLRU(size)
    archive, writer = Server("Fused"), Client("Fused")
    state, oracle, totals = b"", [], Counter()
    try:
        for i, (words, calls) in enumerate(records):
            row = tuple(words)
            archive.write(i, row, writer.write(row, replies=True))
            plan = BloomLRU(size, tuple(map(len, oracle)), state)
            plan.write(row)
            oracle.append(row)
            state = plan.image()
            verify_state(state, oracle, size)
            totals["writes"] += 1
            totals["peak_client"] = max(totals["peak_client"], len(state))
            for step, q in calls:
                plan = BloomLRU(size, tuple(map(len, oracle)), state)
                before_mask = plan.mask
                expected = [(k, row) for k, row in enumerate(oracle) if q in row]
                assert plan.read(q, archive) == expected, step
                totals.update(plan.metrics)
                totals["answers"] += len(expected)
                state = plan.image()
                verify_state(state, oracle, size)
                totals["peak_client"] = max(totals["peak_client"], len(state))
                if before_mask is not None:
                    totals["mixed_reads"] += 1
                    totals["set_bits_on_mixed_reads"] += before_mask.bit_count()
        assert archive.finish().get("selects", 0) == totals["sql"]
        assert totals["reads"] == frozen["reads"] and totals["answers"] == frozen["answers"]
        assert totals["reads"] == totals["all_resident_reads"] + totals["mixed_reads"]
        assert totals["mixed_reads"] == totals["negative_filter_reads"] + totals["sql"]
        totals["exchange"] = 16*totals["sql"] + 8*totals["rows"] + totals["blob"]
        return totals
    finally:
        archive.db.close()


def summarize(group):
    active = [r for r in group if r["reads"]]
    groups = sorted({r["project"] for r in active})
    ids = [groups.index(r["project"]) for r in active]
    draws = np.random.default_rng(860602).integers(len(groups), size=(10000, len(groups)))
    total, paired = {}, {}
    for key in ["HybridLRU", *(f"Bloom{n}" for n in SIZES)]:
        m = Counter()
        for r in group:
            m.update(r[key])
        m["peak_client"] = max(r[key].get("peak_client", 0) for r in group)
        total[key] = dict(m)
        if key == "HybridLRU":
            continue
        delta = np.array([(r["HybridLRU"]["exchange"] - r[key]["exchange"])/r["reads"] for r in active])
        variations = np.bincount(ids, weights=delta)[draws].sum(axis=1)/np.bincount(ids)[draws].sum(axis=1)
        paired[key] = dict(mean=float(delta.mean()), ci=np.quantile(variations, [.025,.975]).tolist(),
                           wins=int(sum(delta < 0)), ties=int(sum(delta == 0)), losses=int(sum(delta > 0)))
    return dict(sessions=len(group), active=len(active), projects=len(groups), totals=total, contrasts=paired)


def execute():
    source = gzread(HYBRID / "inputs.json.gz")
    ids = gzread(HYBRID / "catalog.json.gz")["selected"]
    archive = gzread(HYBRID / "task_metrics.json.gz")
    ledger = {}
    for sid, records in sorted(source.items()):
        meta = ids[sid]
        if meta["run"] not in (2, 3) or meta["prior_project"]:
            continue
        key = f"Spring{meta['run']}/{sid}"
        orig = archive[key]
        row = dict(run=meta["run"], project=meta["project"], reads=orig["reads"], answers=orig["answers"])
        row["HybridLRU"] = {k:orig["methods"]["HybridLRU"].get(k, 0)
                            for k in ("sql", "rows", "blob", "exchange", "all_resident_reads", "peak_client")}
        for size in SIZES:
            row[f"Bloom{size}"] = session(records, size, orig)
        ledger[key] = row
    summary = {f"Spring{run}":summarize([r for r in ledger.values() if r["run"] == run]) for run in (2, 3)}
    return ledger, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    ledger, scores = execute()
    for name, result in (("task_metrics.json.gz", ledger), ("results.json", scores)):
        p = HERE/name
        if args.verify:
            actual = gzread(p) if p.suffix == ".gz" else json.loads(p.read_bytes())
            assert actual == result, name
        else:
            body = json.dumps(result, sort_keys=True, indent=None if p.suffix == ".gz" else 2).encode()+b"\n"
            with p.open("xb") as f:
                f.write(gzip.compress(body, mtime=0) if p.suffix == ".gz" else body)
    for name, data in scores.items():
        print(name, [(k,v["sql"],v["blob"],v["exchange"]) for k,v in data["totals"].items()],
              data["contrasts"]["Bloom16"])


if __name__ == "__main__":
    main()
