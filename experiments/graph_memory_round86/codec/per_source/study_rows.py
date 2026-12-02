"""Replay both fixed per-source filters with one physical Fused SQL implementation."""

import argparse
from collections import Counter
import gzip
import json

import numpy as np

from rows import BloomLRU, FilteredRows, HERE, HYBRID, previous, restore_plan
from routes import Client
from server import Server

POLICIES = ("PlusFused", "RowBloom", "GlobalBloom16", "HybridLRU")
EXTERNAL = HERE.parents[1] / "external"


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def state_of(plan):
    return plan.image() if isinstance(plan, BloomLRU) else plan.serialize()


def verify_prefix(states, widths, gold, extra):
    fulls = {}
    for policy, state in states.items():
        plan = restore_plan(policy, extra, state, widths)
        rows = plan.pool.unpack() if isinstance(plan, BloomLRU) else plan.unpack()
        fulls[policy] = rows
        keys = {k for k, body in rows}
        assert len(keys) == len(rows)
        assert all(previous.unraw(body, widths[k]) == gold[k] for k, body in rows)
        for k, line in enumerate(gold):
            if k in keys:
                continue
            if isinstance(plan, BloomLRU):
                assert all(plan.may_contain(w) for w in line)
            elif widths[k] <= 4:
                assert previous.unraw(plan.sketches[k], widths[k]) == line
            elif isinstance(plan, FilteredRows):
                assert all(plan.maybe(k, w) for w in line)
        assert len(state) <= extra + sum(min(26, (d*52+7)//8) for d in widths)
    assert fulls["PlusFused"] == fulls["RowBloom"] == fulls["HybridLRU"]
    assert states["PlusFused"] == states["HybridLRU"]
    assert len(states["PlusFused"]) == len(states["RowBloom"])


def replay(records, extra):
    gold, widths = [], []
    archives = {p: Server("PlusByte" if p == "HybridLRU" else "Fused") for p in POLICIES}
    writers = {p: Client(a.mode) for p, a in archives.items()}
    counters = {p:Counter(sql=0, rows=0, blob=0, peak=0) for p in POLICIES}
    states = {p:b"" for p in POLICIES}
    counts = Counter(reads=0, answers=0)
    try:
        for i, (words, calls) in enumerate(records):
            row = tuple(words)
            for p in POLICIES:
                plan = restore_plan(p, extra, states[p], widths)
                archives[p].write(i, row, writers[p].write(row, replies=True))
                plan.write(row)
                states[p] = state_of(plan)
                counters[p]["peak"] = max(counters[p]["peak"], len(states[p]))
            widths.append(len(row))
            gold.append(row)
            verify_prefix(states, widths, gold, extra)
            for _, q in calls:
                expected = [(k, w) for k, w in enumerate(gold) if q in w]
                counts["reads"] += 1
                counts["answers"] += len(expected)
                calls_sql = {}
                for p in POLICIES:
                    plan = restore_plan(p, extra, states[p], widths)
                    if isinstance(plan, FilteredRows):
                        missing = {k for k, sketch in enumerate(plan.sketches)
                                   if sketch is not None and widths[k] > 4}
                        true_sources = missing.intersection(k for k, w in expected)
                        got, candidates = plan.read(q, archives[p])
                        assert candidates <= missing and true_sources <= candidates
                        m = counters[p]
                        m["wide_checks"] += len(missing)
                        m["wide_true"] += len(true_sources)
                        m["wide_extra"] += len(candidates - true_sources)
                        m["mixed_reads"] += bool(missing)
                        m["lower_sql"] += bool(true_sources)
                        m["extra_sql"] += bool(candidates) and not true_sources
                    else:
                        got = plan.read(q, archives[p])
                    assert got == expected
                    calls_sql[p] = plan.metrics["sql"]
                    for field in ("sql", "rows", "blob"):
                        counters[p][field] += plan.metrics[field]
                    states[p] = state_of(plan)
                    counters[p]["peak"] = max(counters[p]["peak"], len(states[p]))
                assert calls_sql["PlusFused"] == calls_sql["HybridLRU"]
                for a, b in (("PlusFused","RowBloom"),("RowBloom","PlusFused")):
                    counts[f"only_{a}"] += bool(calls_sql[a] and not calls_sql[b])
                verify_prefix(states, widths, gold, extra)
        for p, m in counters.items():
            assert archives[p].finish().get("selects",0) == m["sql"]
            m["exchange"] = 16*m["sql"] + 8*m["rows"] + m["blob"]
            if p in ("PlusFused", "RowBloom"):
                assert m["sql"] == m["extra_sql"] + m["lower_sql"]
        assert counters["PlusFused"]["lower_sql"] == counters["RowBloom"]["lower_sql"]
    finally:
        for server in archives.values():
            server.db.close()
    return dict(counts=counts, methods=counters)


def aggregate(group, seed):
    active = [r for r in group if r["counts"]["reads"]]
    groups = sorted({r["project"] for r in active})
    ids = [groups.index(r["project"]) for r in active]
    draws = np.random.default_rng(seed).integers(len(groups), size=(10000,len(groups)))
    counts, totals, contrasts = Counter(), {}, {}
    for r in group:
        counts.update(r["counts"])
    for p in POLICIES:
        m = Counter()
        for r in group:
            m.update(r["methods"][p])
        m["peak"] = max(r["methods"][p]["peak"] for r in group)
        totals[p] = m
    for a,b in (("PlusFused","RowBloom"),("PlusFused","GlobalBloom16"),
                ("HybridLRU","GlobalBloom16"),("RowBloom","GlobalBloom16")):
        d = np.array([(r["methods"][a]["exchange"]-r["methods"][b]["exchange"])/r["counts"]["reads"]
                      for r in active])
        variation = np.bincount(ids, weights=d)[draws].sum(axis=1)/np.bincount(ids)[draws].sum(axis=1)
        contrasts[a+"-"+b] = dict(mean=float(d.mean()), ci=np.quantile(variation,[.025,.975]).tolist(),
                                  wins=int(sum(d<0)), ties=int(sum(d==0)), losses=int(sum(d>0)))
    return dict(sessions=len(group),active=len(active),projects=len(groups),counts=counts,totals=totals,contrasts=contrasts)


def measure(transfer):
    src = EXTERNAL if transfer else HYBRID
    ids = load(src/"catalog.json.gz")["selected"]
    old = {} if transfer else load(HYBRID/"task_metrics.json.gz")
    ledger = {}
    for sid, records in sorted(load(src/"inputs.json.gz").items()):
        v = ids[sid]
        if v["prior_project"] or v["run"] not in ((4,) if transfer else (2,3)):
            continue
        key = f"Spring{v['run']}/{sid}"
        for extra in (32,128):
            row = replay(records, extra)
            if extra == 128 and not transfer:
                for k, m in (("sql","sql"),("blob","blob"),("exchange","exchange"),("peak","peak_client")):
                    assert row["methods"]["HybridLRU"][k] == old[key]["methods"]["HybridLRU"].get(m,0)
            ledger[f"{extra}/{key}"] = dict(run=v["run"],extra=extra,task=v["task"],project=v["project"],**row)
    result = {}
    for n in ((4,) if transfer else (2,3)):
        for extra in (32,128):
            result[f"Spring{n}/{extra}"] = aggregate(
                [r for r in ledger.values() if r["run"] == n and r["extra"] == extra], 860604 if transfer else 860603)
    return ledger, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    parser.add_argument("--transfer",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    ledger,summary = measure(args.transfer)
    prefix="transfer_" if args.transfer else ""
    for name,val in (("task_metrics.json.gz",ledger),("results.json",summary)):
        path=HERE/(prefix+name)
        if args.verify:
            out=load(path) if path.suffix==".gz" else json.loads(path.read_bytes())
            assert out==val
        else:
            body=json.dumps(val,indent=None if path.suffix==".gz" else 2,sort_keys=True).encode()+b"\n"
            with path.open("xb") as f:
                f.write(gzip.compress(body,mtime=0) if path.suffix==".gz" else body)
    for k,data in summary.items():
        print(k,dict(data["counts"]),{p:(m["sql"],m["blob"],m["exchange"]) for p,m in data["totals"].items()},
              data["contrasts"]["PlusFused-RowBloom"],flush=True)


if __name__=="__main__":
    main()
