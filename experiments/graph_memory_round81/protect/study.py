"""Replay both external archives, certify every protected subset, and summarize paired costs."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import gzip
import json
from pathlib import Path
from random import Random
from statistics import mean
import sys

from cover import audit_worlds, compile_cover, cost, protects, solve

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0, str(EXP / "graph_memory_round71/groups_external"))
from core import windows

ROSTER = EXP / "graph_memory_round75/transfer/roster.json.gz"
SELECTION = EXP / "graph_memory_round79/cert/routing/audit.json.gz"


def fetch(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def inputs():
    for run in ("3", "4"):
        for w in windows(run):
            groups = w["blocks"]
            yield f'{run}-{w["session"]}-{w["stop"]}', run, w["task"], (w["events"], groups[-1], groups[:-1])
    sel = fetch(SELECTION)["windows"]
    for row in fetch(ROSTER):
        if row["key"] in sel:
            yield row["key"], row["family"], sel[row["key"]]["task_sha256"], (row["events"], row["fixed"], row["groups"])


def check(case):
    leader, prices, fixed_price, constraints = compile_cover(*case)
    gold, worlds, bad = audit_worlds(*case)
    assert leader == gold
    safe = [mask for mask, wrong in enumerate(bad) if wrong is None]
    assert safe == [m for m in range(len(bad)) if protects(m, constraints)]
    counterfeit = [m for m, k in enumerate(worlds) if k == leader and bad[m] is not None]
    for m in counterfeit:
        assert (m & bad[m]) == m and worlds[bad[m]] != leader
    records = {}
    for kind, fees in (("unit", [1] * len(prices)), ("price", prices)):
        methods = solve(fees, constraints)
        minimum = min(cost(mask, fees) for mask in safe)
        opt = [mask for mask in safe if cost(mask, fees) == minimum]
        vals = {m: cost(methods[m], fees) for m in ("exact", "forward", "backwards")}
        assert vals["exact"] == minimum
        assert all(bad[methods[m]] is None for m in vals)
        records[kind] = dict(masks=methods, costs=vals, optima=len(opt), min_opt_count=min(m.bit_count() for m in opt),
                             cheapest_mentions=min(cost(m, prices) for m in opt))
    witness = min(counterfeit, key=lambda m: (m.bit_count(), m)) if counterfeit else None
    return dict(leader=leader, prices=prices, fixed_price=fixed_price, groups=len(prices),
                rivals=len({p for _, row in case[0] for p in row})-1,constraints=len(constraints),
                worlds=len(worlds), nominal_ok=worlds.count(leader), robust=len(safe),
                false_nominal=len(counterfeit), example=None if witness is None else
                [witness, bad[witness], worlds[bad[witness]]], **records)


def fixtures():
    for fixed, groups in ((1,[0]), (1,[1]), (1,[4]), (0,[1])):
        try:
            compile_cover([(1,[2])], fixed, groups)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid group mask was accepted")
    random = Random(811026)
    for _ in range(160):
        n = random.randint(1, 8)
        events = []
        groups = []
        for i in range(n):
            width = random.randint(1, 4)
            events.append((width, random.sample(range(6), width)))
            if i == 0 or random.random() < 0.6:
                groups.append(0)
            groups[-1] |= 1 << i
        check((events, groups[-1], groups[:-1]))


def quantile(values, q):
    return values[int(q * (len(values)-1))]


def summary(rows):
    by_panel = defaultdict(list)
    for uid, row in rows.items():
        by_panel[row["panel"]].append((uid, row))
    reports = {}
    for panel, items in by_panel.items():
        blocks = defaultdict(list)
        counts = Counter()
        for uid, row in items:
            c = row["price"]["costs"]
            heuristic = min(c["forward"], c["backwards"])
            blocks[row["task"]].append(c["exact"] - heuristic)
            counts.update(dict(windows=1, worlds=row["worlds"], nominal=row["nominal_ok"], robust=row["robust"],
                               false_nominal=row["false_nominal"], affected_nominal=bool(row["false_nominal"]),
                               zero_protection=c["exact"] == 0, optional=sum(row["prices"]), fixed=row["fixed_price"],
                               optimum=c["exact"], strong=heuristic, forward=c["forward"], backwards=c["backwards"],
                               groups=row["groups"], minimum_count=row["unit"]["costs"]["exact"],
                               strict_more=row["price"]["min_opt_count"] > row["unit"]["costs"]["exact"],
                               exact_cheaper=c["exact"] < heuristic,
                               tied_price_optima=row["price"]["optima"] > 1))
        task_deltas = [mean(xs) for _, xs in sorted(blocks.items())]
        rng = Random(811027)
        boot = sorted(sum(rng.choices(task_deltas, k=len(task_deltas))) / len(task_deltas) for _ in range(10000))
        reports[panel] = dict(counts=dict(counts), tasks=len(blocks), improved_tasks=sum(x<0 for x in task_deltas),
                              delta_mentions=mean(task_deltas), ci=[quantile(boot,.025),quantile(boot,.975)])
    return reports


def store(name, value, verify):
    path = HERE / name
    raw = (json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n").encode()
    if name.endswith(".gz"):
        raw = gzip.compress(raw, mtime=0)
    if verify:
        assert fetch(path) == value, name
    else:
        with path.open("xb") as file:
            file.write(raw)


def run(verify):
    fixtures()
    rows = {uid:dict(panel=panel, task=task, **check(case)) for uid, panel, task, case in inputs()}
    sizes = Counter(i["panel"] for i in rows.values())
    assert sizes == {"3":435, "4":451, "moatless":73, "codestory":7}, sizes
    result = summary(rows)
    store("answers.json.gz", rows, verify)
    store("results.json", result, verify)
    for k, v in result.items():
        print(k, v)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    run(cli.parse_args().verify)
