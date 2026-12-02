"""Verify exact SQL query plans or measure their complete resident result sets."""
import argparse
from collections import Counter
import gc
import gzip
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import platform
from random import Random
from statistics import mean, median
from time import perf_counter_ns

from engine import (HERE, LEDGER, METHODS, ROSTER, SQL, connect, digest, fixture_audit,
                    load_cases, read, runners, sqlite3, validate)

SEED = 813171
BOOT_SEED = 813172


def save(path, data, verify):
    raw = (json.dumps(data, sort_keys=True, indent=None if path.suffix == ".gz" else 2) + "\n").encode()
    if verify:
        assert read(path) == json.loads(raw), path
    else:
        with path.open("xb") as stream:
            stream.write(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw)


def schedule(keys):
    rng = Random(SEED)
    sequences = {k: [] for k in keys}
    calibration = {}
    for k in keys:
        warm = list(range(len(METHODS)))
        rng.shuffle(warm)
        calibration[k] = warm
        for _ in range(2):
            order = list(range(len(METHODS)))
            rng.shuffle(order)
            shifts = list(range(len(METHODS)))
            rng.shuffle(shifts)
            sequences[k].extend(order[s:]+order[:s] for s in shifts)
        for pos in range(len(METHODS)):
            assert Counter(row[pos] for row in sequences[k]) == dict.fromkeys(range(len(METHODS)), 2)
    passes = []
    for _ in range(15):
        order = list(keys)
        rng.shuffle(order)
        passes.append(order)
    return calibration, sequences, passes


def timed(run, count, checksum):
    start = perf_counter_ns()
    for _ in range(count):
        last = run()
    ns = perf_counter_ns() - start
    assert ns > 0 and digest(last) == checksum
    return ns


def collect(cases, connections, audit):
    import psutil
    proc = psutil.Process()
    allowed = proc.cpu_affinity()
    enabled = gc.isenabled()
    keys = sorted(cases)
    calibration, orders, passes = schedule(keys)
    raw = {k: {m:[] for m in METHODS} for k in keys}
    warm, count = {}, {}
    cold = {k:[] for k in keys}
    run = {k:runners(connections[k], cases[k]) for k in keys}
    example = next(k for k in keys if audit[k]["family"] == "moatless")
    explain = {}
    for m in METHODS[:3]:
        params = {"prune":int(m=="LeaderWorldsSQL"), "world_count":audit[example]["worlds"]}
        sql = SQL["prefix"] if m == "PrefixSQL" else SQL["worlds"]
        explain[m] = connections[example].execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
    try:
        proc.cpu_affinity([allowed[0]])
        gc.disable()
        for k in keys:
            warm[k] = {}
            for idx in calibration[k]:
                m = METHODS[idx]
                warm[k][m] = timed(run[k][m], 3, audit[k]["answer_sha256"][m])
            count[k] = min(16, max(1, ceil(3000000/min(warm[k].values()))))
        for rep in range(10):
            for k in passes[rep]:
                for idx in orders[k][rep]:
                    m = METHODS[idx]
                    raw[k][m].append(timed(run[k][m], count[k], audit[k]["answer_sha256"][m]))
        for order in passes[10:]:
            for k in order:
                start = perf_counter_ns()
                fresh = connect(cases[k])
                ns = perf_counter_ns()-start
                try:
                    assert ns > 0 and fresh.execute("PRAGMA query_only").fetchone() == (1,)
                    cold[k].append(ns)
                finally:
                    fresh.close()
    finally:
        if enabled:
            gc.enable()
        proc.cpu_affinity(allowed)
    # Store every position without repeating long window IDs in each pass.
    ids = {k:i for i,k in enumerate(keys)}
    return {"keys":keys, "ns":raw, "cold_ns":cold, "calibration_ns":warm, "calls":count,
            "calibration_orders":calibration, "method_orders":orders, "passes":[[ids[k] for k in p] for p in passes],
            "methods":METHODS, "seed":SEED, "cpu":allowed[0], "python":platform.python_version(),
            "os":platform.platform(), "processor":platform.processor(), "sqlite":sqlite3.sqlite_version,
            "sqlite_options":[row[0] for row in connections[example].execute("PRAGMA compile_options")],
            "explain_window":example, "explain":explain}


def q(values, p):
    return sorted(values)[ceil(len(values)*p)-1]


def metrics(values):
    return {"mean":mean(values), "p50":median(values), "p95":q(values,.95)}


def panel(keys, audit, timing):
    rows = []
    for k in keys:
        reps = timing["ns"][k]
        assert set(reps) == set(METHODS) and all(len(v)==10 and min(v)>0 for v in reps.values())
        count = timing["calls"][k]
        assert count == min(16,max(1,ceil(3000000/min(timing["calibration_ns"][k].values()))))
        assert len(timing["cold_ns"][k]) == 5 and min(timing["cold_ns"][k]) > 0
        row = {m:median(ns)/(1000*count) for m,ns in reps.items()}
        row["ColdBuild"] = median(timing["cold_ns"][k])/1000
        rows.append(row)
    times = {m:metrics([r[m] for r in rows]) for m in (*METHODS,"ColdBuild")}
    rng = Random(BOOT_SEED)
    samples = [rng.choices(range(len(rows)), k=len(rows)) for _ in range(10000)]
    contrasts = {}
    for lhs,rhs in (("PrefixSQL","LeaderWorldsSQL"), ("PrefixSQL","WorldsSQL"),
                    ("LeaderWorldsSQL","WorldsSQL"), ("PrefixSQL","PackedPy"), ("PrefixSQL","SparsePy")):
        delta = [r[lhs]-r[rhs] for r in rows]
        boot = [sum(delta[j] for j in sample)/len(rows) for sample in samples]
        contrasts[lhs+"-"+rhs] = {**metrics(delta), "ci95":[q(boot,.025),q(boot,.975)],
                                    "wins":sum(v<0 for v in delta), "losses":sum(v>0 for v in delta),
                                    "ties":delta.count(0)}
    work = {field:sum(audit[k][field] for k in keys) for field in
            ("rivals","reachable","events","mentions","group_rows","worlds","leader_worlds")}
    ranges = {field:[min(audit[k][field] for k in keys),max(audit[k][field] for k in keys)]
              for field in ("rivals","groups","worlds","leader_worlds")}
    return {"tasks":len(keys), "times_us":times, "paired_us":contrasts, "work":work, "range":ranges,
            "calibrated_calls":[min(timing["calls"][k] for k in keys),max(timing["calls"][k] for k in keys)]}


def analyze(cases, audit, timing):
    keys = sorted(cases)
    warm, orders, passes = schedule(keys)
    assert timing["keys"]==keys and timing["method_orders"]==orders and timing["calibration_orders"]==warm
    ids = {k:i for i,k in enumerate(keys)}
    assert timing["passes"]==[[ids[k] for k in p] for p in passes]
    assert tuple(timing["methods"])==METHODS and timing["seed"]==SEED
    family_count = Counter(audit[k]["family"] for k in keys)
    assert family_count == {"moatless":73,"codestory":7}
    result = {}
    for family in family_count:
        tasks = [k for k in keys if audit[k]["family"]==family]
        assert len(tasks)==len({audit[k]["task_sha256"] for k in tasks})
        result[family] = {"all":panel(tasks, audit, timing)}
        for label, small in (("g_le_4",True), ("g_gt_4",False)):
            subset = [k for k in tasks if (audit[k]["groups"]<=4)==small]
            result[family][label] = panel(subset,audit,timing) if subset else {"tasks":0}
    return result


def reproduce(out=HERE, verify=True):
    out.mkdir(exist_ok=True, parents=True)
    files = [out/n for n in ("audit.json.gz","times.json.gz","results.json")]
    if not verify and any(f.exists() for f in files):
        raise FileExistsError("Use a new output directory for a fresh timing run.")
    cases, archived = load_cases()
    audit = {}
    conns = {}
    try:
        fixtures = fixture_audit()
        for k,case in cases.items():
            conns[k] = connect(case)
            audit[k] = {**validate(conns[k],case,archived[k]), "family":archived[k]["family"],
                        "task_sha256":archived[k]["task"]}
        hashes = {p.name:sha256(p.read_bytes()).hexdigest() for p in (ROSTER,LEDGER)}
        save(files[0],{"cases":audit,"fixtures":fixtures,"inputs_sha256":hashes},verify)
        if verify:
            timing = read(files[1])
        else:
            timing = collect(cases,conns,audit)
            save(files[1],timing,False)
        result = analyze(cases,audit,timing)
        save(files[2],result,verify)
    finally:
        for conn in conns.values():
            conn.close()
    print("Validated 80 archive windows and",fixtures["cases"],"fixtures.")
    print("Moatless PrefixSQL minus LeaderWorldsSQL (us):",result["moatless"]["all"]["paired_us"]["PrefixSQL-LeaderWorldsSQL"])
    return result


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,default=HERE)
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    reproduce(args.out,args.verify)
