"""Width-five ordinal lookup. 'measure' writes once; '--verify' replays without a timer."""
import argparse
from collections import Counter, defaultdict
import gc
import gzip
import json
import os
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
import sys
import time

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import forecast as upstream
from sqlcodec import pack, unpack

PANELS = ("CursorRead1", "CursorRead2", "Claude3", "Claude4")
METHODS = ("Scan", "Index")
MODES = ("whole", "read")
INDEX = "SELECT pos FROM ordinal WHERE source=?1 AND file=?2"
SCAN = """
 WITH archive_hex(h,q) AS (
   SELECT hex(payload), printf('%013X',?2) FROM archive WHERE source=?1 LIMIT 1 OFFSET 0),
 found(pos) AS (
   SELECT CASE
       WHEN substr(h,1,13)=q THEN x'00'
       WHEN substr(h,14,13)=q THEN x'01'
       WHEN substr(h,27,13)=q THEN x'02'
       WHEN substr(h,40,13)=q THEN x'03'
       WHEN substr(h,53,13)=q THEN x'04'
   END FROM archive_hex LIMIT 1 OFFSET 0)
 SELECT pos FROM found WHERE pos IS NOT NULL
"""


def load():
    seal = upstream.get("seal.json")
    assert seal["sources"] == upstream.sources()
    assert all(upstream.digest(upstream.HERE / n) == h for n, h in seal["files"].items())
    frozen = upstream.get("forecasts.json.gz")
    panels, counts = {}, {}
    for panel in PANELS:
        counts[panel] = Counter()
        for sid, task, project, records in upstream.provenance.panel_sessions(panel):
            key = panel + "/" + sid
            ft, fp, pred = frozen[key]
            assert ft == task and fp == project and len(records) == len(pred)
            counts[panel]["historical_sessions"] += 1
            groups = []
            for index, (rec, (d, calls)) in enumerate(zip(records, pred, strict=True)):
                assert len(rec.paths) == d
                if d != 5:
                    continue
                ps = tuple(upstream.mapped(panel, x) for x in rec.paths)
                qs = tuple(upstream.mapped(panel, q) for _, q in rec.queries)
                assert len(set(ps)) == 5
                for (event, _), q, (fevent, ops) in zip(rec.queries, qs, calls, strict=True):
                    assert event == fevent and ops[0] == [1, int(q in ps), int(q in ps)]
                groups.append((index, ps, qs))
            if groups:
                panels[key] = (panel, task, groups)
    return panels, counts


def connect(method):
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA page_size=4096")
    db.execute("CREATE TABLE archive(source INTEGER PRIMARY KEY,payload BLOB NOT NULL)")
    if method == "Index":
        db.execute("""CREATE TABLE ordinal(source INTEGER NOT NULL,file INTEGER NOT NULL,
                   pos BLOB NOT NULL, PRIMARY KEY(source,file)) WITHOUT ROWID""")
    return db


def write(db, method, index, words):
    payload = pack(words)
    code = pack(tuple(x ^ words[0] for x in words[1:]))
    db.execute("INSERT INTO archive VALUES (?,?)", (index, payload))
    if method == "Index":
        db.executemany("INSERT INTO ordinal VALUES (?,?,?)",
                       ((index, x, bytes((j,))) for j, x in enumerate(words)))
    return code


def lookup(db, sql, index, q, code):
    row = db.execute(sql, (index, q)).fetchone()
    if row is None:
        return None, ()
    blob, = row
    deltas = (0,) + unpack(code, 4)
    head = q ^ deltas[blob[0]]
    return blob, tuple(head ^ d for d in deltas)


def baseline_pages(db):
    return db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]


def check(db, method, groups, codes, outputs, empty_size):
    expected = [(bytes((words.index(q),)), words) if q in words else (None, ())
                for _, words, qs in groups for q in qs]
    assert outputs == expected
    assert all(len(codes[i]) == 26 for i, _, _ in groups)
    stored = list(db.execute("SELECT source,payload FROM archive ORDER BY source"))
    assert stored == [(i, pack(words)) for i, words, _ in sorted(groups)]
    n, size = db.execute("SELECT count(*),sum(length(payload)) FROM archive").fetchone()
    count, posbytes = (db.execute("SELECT count(*),sum(length(pos)) FROM ordinal").fetchone()
                       if method == "Index" else (0, 0))
    assert n == len(groups) and size == 33*n and count == posbytes == (5*n if method == "Index" else 0)
    try:
        table_bytes = dict(db.execute("SELECT name,sum(pgsize) FROM dbstat GROUP BY name"))
    except sqlite3.OperationalError:
        table_bytes = {}
    return {"sources": n, "unqueried": sum(not qs for _, _, qs in groups), "requests": len(expected),
            "positive": sum(bool(decoded) for _, decoded in outputs), "response_bytes": sum(len(b or b"") for b, _ in outputs),
            "client_bytes": sum(map(len, codes.values())), "archive_bytes": size, "postings": count,
            "ordinal_bytes": posbytes, "logical_keys": 15*count, "schema_pages_bytes": empty_size,
            "final_pages_bytes": baseline_pages(db), "ordinal_table_bytes": table_bytes.get("ordinal", 0) if table_bytes else None}


def exercise(method, mode, groups, audit=False):
    # Timing includes materializing the same caller results for both physical plans.
    sql = SCAN if method == "Scan" else INDEX
    if mode == "whole" and not audit:
        start = time.perf_counter_ns()
    db = connect(method)
    codes, outputs = {}, []
    if audit:
        empty_size = baseline_pages(db)
    if mode == "read":
        with db:
            for i, words, _ in groups:
                codes[i] = write(db, method, i, words)
        if not audit:
            start = time.perf_counter_ns()
        for i, _, qs in groups:
            for q in qs:
                outputs.append(lookup(db, sql, i, q, codes[i]))
        if not audit:
            elapsed = time.perf_counter_ns() - start
    else:
        with db:
            for i, words, qs in groups:
                codes[i] = write(db, method, i, words)
                for q in qs:
                    outputs.append(lookup(db, sql, i, q, codes[i]))
    if audit:
        receipt = check(db, method, groups, codes, outputs, empty_size)
    db.close()
    if audit:
        return receipt
    if mode == "whole":
        return time.perf_counter_ns() - start
    return elapsed


def synthetic():
    wordlist = (0x123456789ABCD, 0x23456789ABCDE, 0x3456789ABCDEF, 0, (1<<52)-1)
    digits = pack(wordlist).hex()
    # Many of these 13-nibble strings occur in the payload at a non-word boundary.
    wrong = {int(digits[j:j+13], 16) for j in range(len(digits)-12) if j % 13} - set(wordlist)
    groups = [(13, wordlist, tuple(wordlist) + tuple(sorted(wrong)))]
    for method in METHODS:
        res = exercise(method, "whole", groups, audit=True)
        assert res["response_bytes"] == 5
    return len(wrong) + 5


def schedule(data):
    rng = random.Random(831102)
    keys = sorted(data)
    rng.shuffle(keys)
    for key in keys:
        modes = list(MODES)
        rng.shuffle(modes)
        for mode in modes:
            order = []
            for _ in range(4):
                first = rng.randrange(2)
                order.extend((first, 1-first))
            yield key, mode, order


def timing(data):
    rows = {k: {} for k in data}
    for key, mode, order in schedule(data):
        groups = data[key][2]
        for m in METHODS:
            exercise(m, mode, groups)
        vals = {m: [] for m in METHODS}
        for first in order:
            for m in (METHODS[first], METHODS[1-first]):
                vals[m].append(exercise(m, mode, groups))
        rows[key][mode] = {"first": order, "ns": vals}
    return rows


def ci(xs):
    a = np.array(xs, dtype=float)
    boot = np.random.default_rng(831101).choice(a, (10000, len(a))).mean(axis=1)
    return {"mean": float(a.mean()), "ci95": np.quantile(boot, [.025,.975]).tolist(),
            "scan_faster": int((a<0).sum()), "ties": int((a==0).sum()), "index_faster": int((a>0).sum())}


def summarize(data, counts, times):
    checks = synthetic()
    audits = {}
    for key, (_, _, groups) in data.items():
        audits[key] = {m: exercise(m, "whole", groups, audit=True) for m in METHODS}
        for m in METHODS:
            assert exercise(m, "read", groups, audit=True) == audits[key][m]
    planned = {(k, mode): order for k, mode, order in schedule(data)}
    assert times.keys() == data.keys()
    for key, stages in times.items():
        assert set(stages) == set(MODES)
        for mode, stage in stages.items():
            assert stage["first"] == planned[key, mode] and stage["first"].count(0) == 4
            assert set(stage["ns"]) == set(METHODS)
            assert all(len(v) == 8 and all(type(t) is int and t > 0 for t in v) for v in stage["ns"].values())
    result = {"synthetic_queries": checks, "panels": {}}
    for panel in PANELS:
        keys = [k for k in sorted(data) if data[k][0] == panel]
        tasks = defaultdict(list)
        for k in keys:
            tasks[data[k][1]].append(k)
        stats = {"sessions": len(keys), **counts[panel], "tasks": len(tasks), "methods": {}}
        counts_req = {t: sum(audits[k]["Scan"]["requests"] for k in ks) for t, ks in tasks.items()}
        stats["tasks_with_queries"] = sum(bool(v) for v in counts_req.values())
        for method in METHODS:
            a = Counter()
            for k in keys:
                a.update({field:v for field, v in audits[k][method].items() if v is not None})
            stats["methods"][method] = dict(a)
        for mode in MODES:
            per = {m: {t: sum(median(times[k][mode]["ns"][m]) for k in ks)/1000 for t,ks in tasks.items()}
                   for m in METHODS}
            active = sorted(t for t, n in counts_req.items() if n)
            # Pure read time on zero-call sessions contains only interpreter loop overhead.
            diffs = [(per["Scan"][t]-per["Index"][t])/counts_req[t] for t in active]
            stats[mode] = {"scan_minus_index_us": ci(diffs),
                           "task_mean_us": {m: sum(per[m][t]/counts_req[t] for t in active)/len(active) for m in METHODS},
                           "including_all_sessions_us": {m: sum(per[m].values())/sum(counts_req.values()) for m in METHODS}}
        result["panels"][panel] = stats
    return audits, result


def object_file(name, obj, verify):
    path = HERE / name
    if verify:
        with (gzip.open if name.endswith(".gz") else open)(path, "rt", encoding="utf-8") as f:
            assert json.load(f) == obj, name
        return
    raw = json.dumps(obj, separators=(",", ":"), sort_keys=True).encode() if name.endswith(".gz") else (
          json.dumps(obj, indent=2, sort_keys=True)+"\n").encode()
    with path.open("xb") as f:
        f.write(gzip.compress(raw, mtime=0) if name.endswith(".gz") else raw)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    if not __debug__ or args.verify == args.measure:
        cli.error("choose --verify or --measure and use normal (non-optimized) Python")
    data, counts = load()
    if args.measure:
        if any((HERE / n).exists() for n in ("times.json.gz", "audit.json.gz", "results.json", "environment.json")):
            raise FileExistsError("timing outputs already exist")
        gc.disable()
        try:
            times = timing(data)
        finally:
            gc.enable()
        object_file("times.json.gz", times, False)
        env = {"python": sys.version, "implementation": platform.python_implementation(), "os": platform.platform(),
               "processor": platform.processor(), "cpu_count": os.cpu_count(), "sqlite": sqlite3.sqlite_version,
               "numpy": np.__version__, "page_size": 4096, "gc_during_timing": False, "repeats": 8,
               "warmups_per_plan_mode": 1, "clock": str(time.get_clock_info("perf_counter"))}
        object_file("environment.json", env, False)
    else:
        with gzip.open(HERE / "times.json.gz", "rt", encoding="utf-8") as f:
            times = json.load(f)
    audits, result = summarize(data, counts, times)
    object_file("audit.json.gz", audits, args.verify)
    object_file("results.json", result, args.verify)
    print("Physical width-five tasks and whole-session Scan-Index microseconds:")
    for panel, p in result["panels"].items():
        print(panel, p["tasks_with_queries"], p["whole"]["scan_minus_index_us"])

