"""Inputs, scheduling and read-only replay support for the position indexing study."""
from collections import Counter
import gc
import gzip
import hashlib
import json
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
import sys
import time

import numpy as np

from engine import Archive

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "graph_memory_round83/codec"
sys.path.insert(0, str(OLD))
import forecast as previous

PANELS = ("CursorRead1", "CursorRead2", "Claude3", "Claude4")
CANDIDATES = ("1", "2", "4", "8")


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(n):
    p = HERE / n
    with (gzip.open if p.suffix == ".gz" else open)(p, "rt", encoding="utf-8") as f:
        return json.load(f)


def store(name, value, verify):
    if verify:
        if read(name) != value:
            raise ValueError(f"{name} did not reproduce")
        return
    p = HERE / name
    raw = json.dumps(value, sort_keys=True, indent=None if p.suffix == ".gz" else 2).encode("utf-8")
    with p.open("xb") as f:
        f.write(gzip.compress(raw, mtime=0) if p.suffix == ".gz" else raw + b"\n")


def inputs(panel, training=False):
    old_seal = previous.get("seal.json")
    assert old_seal["sources"] == previous.sources()
    if training:
        assert panel == "Claude3"
        stream = previous.rt.sessions(panel, True)
    else:
        stream = previous.provenance.panel_sessions(panel)
    data = {}
    next_key = 0
    for sid, task, proj, records in stream:
        assert task not in data and previous.rt.training_project(proj) == training
        groups = []
        for record in records:
            assert len(record.paths) == len(set(record.paths))
            groups.append((next_key, tuple(record.paths), tuple(q for _, q in record.queries)))
            next_key += 1
        data[task] = {"sid": sid, "task": task, "project": proj,
                      "vocab": sid if panel.startswith("Cursor") else proj, "groups": groups}
    return data


def synthetic():
    session = {"task": "toy", "vocab": "toy", "groups": [(0, (), (9,)), (1, (12,), (12,9,12)),
               (2, tuple(range(15)), tuple(range(16))*2), (3, (31,16,5,12,8), tuple())]}
    for mode in ("Eager", "Never", "Local", 1, 2, 4, 8):
        s = Archive(mode)
        _, counters = s.run(session, audit=True)
        assert counters["hits"] == 32 and counters["requests"] == 36
        f = s.footprint()
        assert f["archive_bytes"] == 84 and f["sources"] == 4
        s.close()


def environment():
    return {"os": platform.platform(), "python": sys.version, "processor": platform.processor(),
            "sqlite": sqlite3.sqlite_version, "numpy": np.__version__, "clock": str(time.get_clock_info("perf_counter")),
            "page_bytes": 4096, "repeats": 8, "gc_during_timing": False}


def schedule(data, methods, seed):
    rng = random.Random(seed)
    schedule_rows = []
    for _block in range(2):
        names = list(methods)
        rng.shuffle(names)
        shifts = list(range(4))
        rng.shuffle(shifts)
        for shift in shifts:
            tasks = sorted(data)
            rng.shuffle(tasks)
            schedule_rows.append((names[shift:]+names[:shift], tasks))
    return schedule_rows


def measure(data, methods, seed, tail=False):
    synthetic()
    trials = []
    gc.disable()
    try:
        for i, (names, tasks) in enumerate(schedule(data, methods, seed)):
            row = {"order": names, "tasks": tasks, "methods": {}}
            for name in names:
                mode = methods[name]
                ticks, per_task = {}, {}
                all_start = time.perf_counter_ns()
                db = Archive(mode)
                for t in tasks:
                    start = time.perf_counter_ns()
                    latency, _ = db.run(data[t], event_timing=tail)
                    ticks[t] = time.perf_counter_ns()-start
                    if tail:
                        per_task[t] = latency
                db.close()
                all_ns = time.perf_counter_ns()-all_start
                row["methods"][name] = {"tasks_ns": ticks, "all_ns": all_ns}
                if tail:
                    row["methods"][name]["request_ns"] = per_task
            trials.append(row)
            if tail:
                break
    finally:
        gc.enable()
    return trials


def inspect_journal(data, methods, seed, trials, tail=False):
    expected = schedule(data, methods, seed)
    if tail:
        expected = expected[:1]
    assert len(trials) == len(expected)
    nq = {t: sum(len(q) for _,_,q in s["groups"]) for t,s in data.items()}
    for row, (order, tasks) in zip(trials, expected, strict=True):
        assert row["order"] == order and row["tasks"] == tasks and set(row["methods"]) == set(methods)
        for m in methods:
            saved = row["methods"][m]
            ns = saved["tasks_ns"]
            assert set(ns) == set(tasks) and all(t > 0 for t in ns.values())
            assert saved["all_ns"] >= sum(ns.values())
            if tail:
                vals = saved["request_ns"]
                assert all(len(vals[t]) == nq[t] and all(x>0 for x in vals[t]) for t in tasks)


def task_times(data, methods, trials):
    return {m: {t: median(row["methods"][m]["tasks_ns"][t] for row in trials)/1000 for t in data} for m in methods}


def audit(data, methods):
    results = {}
    for method, mode in methods.items():
        db = Archive(mode)
        empty = db.bytes()
        counts = Counter()
        for t in sorted(data):
            _, c = db.run(data[t], audit=True)
            counts.update(c)
        fp = db.footprint()
        assert fp["sources"] == counts["sources"] and fp["archive_bytes"] == 4*counts["source_words"]
        if isinstance(mode, int):
            assert fp["indexed_sources"] == counts["promotions"]
        results[method] = {"operations": dict(counts), "storage": {**fp, "baseline_bytes": empty}}
        db.close()
    return results

