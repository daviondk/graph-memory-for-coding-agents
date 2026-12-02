"""Reproduce the registered cost-based query planning comparison. Requires Python 3.12+ and psutil."""
import argparse
from collections import Counter
import gc
import gzip
from hashlib import sha256
import json
from pathlib import Path
import platform
from random import Random
from statistics import mean, median
from time import perf_counter_ns

import psutil

from model import CERT, Dispatcher, HERE, PHYSICAL, study, training
from workload import make_workload, OLD_AUDIT, ROSTER

METHODS = (*PHYSICAL, "Route", "Size", "Cost")
REPETITIONS = 12
SEED = 800521
BOOT_SEED = 800522


def schedule(keys):
    rng = Random(SEED)
    sequences = {key: [] for key in keys}
    for key in keys:
        for _ in range(2):
            base = list(range(len(METHODS)))
            rng.shuffle(base)
            offsets = list(range(len(METHODS)))
            rng.shuffle(offsets)
            sequences[key].extend([base[i:] + base[:i] for i in offsets])
        for pos in range(len(METHODS)):
            assert Counter(row[pos] for row in sequences[key]) == dict.fromkeys(range(len(METHODS)), 2)
    order = list(range(len(keys)))
    passes = []
    for _ in range(REPETITIONS):
        rng.shuffle(order)
        passes.append(order.copy())
    return sequences, passes


def collect(requests, dispatcher):
    methods = dispatcher.methods()
    keys = sorted(requests)
    sequences, passes = schedule(keys)
    raw = {key: {m: [] for m in METHODS} for key in keys}
    proc = psutil.Process()
    allowed = proc.cpu_affinity()
    gc_enabled = gc.isenabled()
    try:
        proc.cpu_affinity([allowed[0]])
        gc.disable()
        for case, paths, truth in requests.values():
            for run in methods.values():
                assert run(case, paths) == truth
        for repeat, ordering in enumerate(passes):
            for index in ordering:
                key = keys[index]
                case, paths, truth = requests[key]
                for which in sequences[key][repeat]:
                    method = METHODS[which]
                    run = methods[method]
                    start = perf_counter_ns()
                    result = run(case, paths)
                    ns = perf_counter_ns() - start
                    assert ns > 0 and result == truth
                    raw[key][method].append(ns)
    finally:
        if gc_enabled:
            gc.enable()
        proc.cpu_affinity(allowed)
    return {"keys": keys, "passes": passes, "position_orders": [sequences[key] for key in keys],
            "methods": list(METHODS), "ns": [raw[key] for key in keys], "seed": SEED,
            "cpu": allowed[0], "python": platform.python_version(), "platform": platform.platform(),
            "psutil": psutil.__version__, "machine": platform.machine(), "processor": platform.processor()}


def metrics(values):
    return {"mean": mean(values), "p50": median(values), "p95": study.quantile(values, .95)}


def panel(rows):
    times = {m: metrics([r[m] for r in rows]) for m in (*METHODS, "Ideal")}
    selection = {}
    for policy in ("Route", "Size", "Cost"):
        choices = [r["choice"][policy] for r in rows]
        selected = [r[m] for r, m in zip(rows, choices, strict=True)]
        excess = [t - r["Ideal"] for r, t in zip(rows, selected, strict=True)]
        overhead = [r[policy] - t for r, t in zip(rows, selected, strict=True)]
        selection[policy] = {"plans": dict(Counter(choices)), "misses": sum(v > 0 for v in excess),
                             "regret_us": metrics(excess), "dispatch_minus_selected_us": metrics(overhead)}
    differences = {}
    rng = Random(BOOT_SEED)
    indices = range(len(rows))
    samples = [rng.choices(indices, k=len(rows)) for _ in range(5000)]
    for baseline in (*PHYSICAL, "Route", "Size", "Ideal"):
        values = [r["Cost"] - r[baseline] for r in rows]
        boots = sorted(sum(values[i] for i in sample) / len(rows) for sample in samples)
        differences[baseline] = {**metrics(values), "ci95": [study.quantile(boots, .025), study.quantile(boots, .975)],
                                 "upper95": study.quantile(boots, .95), "wins": sum(v < 0 for v in values),
                                 "ties": values.count(0), "min": min(values), "max": max(values)}
    return {"tasks": len(rows), "times_us": times, "cost_minus_us": differences, "selection": selection}


def aggregate(timing, audit):
    groups = {}
    keys = [tuple(k) for k in timing["keys"]]
    assert keys == sorted((uid, sc) for uid, item in audit.items() for sc in item["scenarios"])
    seq, passes = schedule(keys)
    assert [seq[k] for k in keys] == timing["position_orders"] and passes == timing["passes"]
    assert timing["methods"] == list(METHODS) and timing["seed"] == SEED
    for (uid, sc), durations in zip(keys, timing["ns"], strict=True):
        assert set(durations) == set(METHODS)
        assert all(len(rep) == REPETITIONS and min(rep) > 0 for rep in durations.values())
        med = {m: median(rep) / 1000 for m, rep in durations.items()}
        meta = audit[uid]
        med["Ideal"] = min(med[m] for m in PHYSICAL)
        med["choice"] = meta["scenarios"][sc]["choice"]
        groups.setdefault(meta["family"], {}).setdefault(sc, []).append(med)
    return {f: {sc: panel(rows) for sc, rows in blocks.items()} for f, blocks in groups.items()}


def save(path, obj, verify):
    encoded = json.dumps(obj, sort_keys=True, ensure_ascii=True,
                         indent=None if path.suffix == ".gz" else 2).encode() + b"\n"
    if verify:
        assert study.read(path) == json.loads(encoded), path
    else:
        with path.open("xb") as f:
            f.write(gzip.compress(encoded, mtime=0) if path.suffix == ".gz" else encoded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    model_path, audit_path, times_path, result_path = (
        args.out / p for p in ("model.json", "audit.json.gz", "times.json.gz", "summary.json"))
    if not args.verify and any(p.exists() for p in (model_path, audit_path, times_path, result_path)):
        parser.error("Use a new output directory to collect a fresh measurement.")
    models = training()
    save(model_path, models, args.verify)
    dispatcher = Dispatcher(models)
    audit, requests = make_workload(dispatcher)
    sources = (ROSTER, OLD_AUDIT, CERT / "relative" / "audit.json.gz", CERT / "relative" / "times.json.gz")
    hashes = {p.relative_to(study.EXP).as_posix(): sha256(p.read_bytes()).hexdigest() for p in sources}
    save(audit_path, {"windows": audit, "input_sha256": hashes}, args.verify)
    if args.verify:
        timing = study.read(times_path)
    else:
        timing = collect(requests, dispatcher)
        save(times_path, timing, False)
    results = aggregate(timing, audit)
    save(result_path, results, args.verify)
    primary = results["moatless"]["last"]["cost_minus_us"]["Route"]
    print(f"{len(audit)} windows, {len(requests)} batches, {REPETITIONS} repeats, CPU {timing['cpu']}.")
    print("Moatless last, Cost minus Route (us):", primary)


if __name__ == "__main__":
    main()
