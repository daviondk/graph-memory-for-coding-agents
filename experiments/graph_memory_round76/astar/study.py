"""Exhaustive ground truth, randomized within-query timing and task sensitivity."""
from collections import Counter
import gc
import gzip
from hashlib import sha256
import json
from math import inf
import platform
from random import Random
from statistics import median
import sys
import time
import psutil
from engine import HERE, R75, MODES, Frontier, World, prices, solve
from plans import prepare, reference

S = "cf34dd3bfb19b11ad9de006a95047ccaab5697bb57f5c22efecb16551cdeaf4c"
SEED = 760721


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def save(path, data):
    raw = (json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
    if path.suffix == ".gz":
        raw = gzip.compress(raw, mtime=0)
    if "--verify" in sys.argv:
        assert path.read_bytes() == raw, path
    else:
        with path.open("xb") as f:
            f.write(raw)


def panel():
    file = R75 / "cold/roster.json.gz"
    assert sha256(file.read_bytes()).hexdigest() == S
    data = read(file)
    assert len({w["sha"] for w in data}) == len(data) == 76
    return data


def inputs(w):
    return [w[k] for k in ("events", "fixed", "groups", "target")]


def oracle(events, fixed, groups, target):
    prep = prepare(events)
    worlds = [fixed]
    # Compute prices independently by decoding event masks, without calling the query.
    weights = []
    for group in groups:
        worlds += [old | group for old in worlds]
        bits = [i for i in range(len(events)) if (group >> i) & 1]
        weights.append(max(1, sum(len(events[i][1]) for i in bits)))
    assert weights == prices(events, groups)
    full = len(worlds) - 1
    answer = None
    local = [inf] * (full + 1)
    wins = []
    for m in range(full + 1):
        ids = reference(prep, worlds[m ^ full])
        if len(ids) < 2 or ids[1] != target:
            continue
        total = sum(v for i, v in enumerate(weights) if (m >> i) & 1)
        key = (total, m.bit_count(), m)
        local[m] = 0
        wins.append(key)
        answer = key if answer is None else min(answer, key)
    # Exact remaining price from every state by a reverse traversal of the removal lattice.
    for m in range(full, -1, -1):
        if local[m] == 0:
            continue
        for i, w in enumerate(weights):
            if not (m & (1 << i)):
                local[m] = min(local[m], w + local[m | (1 << i)])
    state = World(events, fixed, groups, target)
    f = Frontier(state, weights)
    status = Counter()
    for m, exact in enumerate(local):
        mark, bound = f.assess(m, "astar")
        assert bound <= exact, (m, bound, exact)
        assert (mark is True) == (exact == 0)
        if bound == inf:
            assert exact == inf
            status["proved_dead"] += 1
        elif bound == exact:
            status["finite_tight"] += 1
        else:
            status["finite_slack"] += 1
    if state.dropped:
        state.move(0)
    assert not state.impossible() or answer is None or state.second()
    if answer is not None:
        assert local[0] == answer[0]
    else:
        assert local[0] == inf
    tied = sum(k[:2] == answer[:2] for k in wins) if answer else 0
    unit = min(((l, m) for _, l, m in wins), default=None)
    return answer, dict(worlds=full + 1, heuristic=status, optimum_mask_ties=tied,
                        unit_optimum=unit, min_price=min(weights, default=None), max_price=max(weights, default=None))


def correctness(data):
    rows = []
    expected = {}
    for w in data:
        args = inputs(w)
        answer, proof = oracle(*args)
        counters = {}
        for mode in MODES:
            stat = Counter()
            actual = solve(*args, mode, stat)
            assert actual == answer, (w["sha"], mode, actual, answer)
            counters[mode] = stat
        expected[w["sha"]] = answer
        rows.append(dict(sha=w["sha"], task=w["task"], answer=answer, stats=counters, **proof))
    return rows, expected


def timed(data, answers):
    proc = psutil.Process()
    allowed = proc.cpu_affinity()
    proc.cpu_affinity([allowed[-1]])
    disabled = gc.isenabled()
    metadata = dict(affinity=proc.cpu_affinity(), python=sys.version, os=platform.platform(),
                    seed=SEED, timer_resolution_ns=time.get_clock_info("perf_counter").resolution * 1e9)
    try:
        # Uninstrumented warm-up per query and arm prior to timing.
        for w in data:
            for mode in MODES:
                assert solve(*inputs(w), mode) == answers[w["sha"]]
        rng = Random(SEED)
        orders = {}
        for w in data:
            order = list(MODES)
            rng.shuffle(order)
            permutations6 = []
            for seq in (order, list(reversed(order))):
                for i in range(3):
                    permutations6.append(seq[i:] + seq[:i])
            assert len({tuple(seq) for seq in permutations6}) == 6
            orders[w["sha"]] = permutations6
        logs = []
        metadata["load_before"] = psutil.cpu_percent(interval=.15)
        gc.disable()
        for rep in range(6):
            cases = data.copy()
            rng.shuffle(cases)
            for w in cases:
                sha = w["sha"]
                args = inputs(w)
                for mode in orders[sha][rep]:
                    start = time.perf_counter_ns()
                    a = solve(*args, mode)
                    elapsed = time.perf_counter_ns() - start
                    assert a == answers[sha] and elapsed > 0
                    logs.append([rep, sha, mode, elapsed])
    finally:
        if disabled:
            gc.enable()
        proc.cpu_affinity(allowed)
    metadata["load_after"] = psutil.cpu_percent(interval=.15)
    return dict(raw=logs, meta=metadata)


def pct95(vals):
    s = sorted(vals)
    x = .95 * (len(s) - 1)
    j = int(x)
    return s[j] + (x-j) * (s[min(j+1, len(s)-1)] - s[j])


def aggregate(rows, times):
    by_query = {r["sha"]: {m: [] for m in MODES} for r in rows}
    for rep, sha, m, ns in times["raw"]:
        assert len(by_query[sha][m]) == rep
        by_query[sha][m].append(ns / 1000)
    qu = {q: {m: median(a) for m, a in v.items()} for q, v in by_query.items()}
    assert all(len(a)==6 for v in by_query.values() for a in v.values())
    def group(part):
        ms = {m: [qu[r["sha"]][m] for r in part] for m in MODES}
        metrics = {}
        for m, vals in ms.items():
            total = Counter()
            for r in part:
                total.update(r["stats"][m])
            metrics[m] = dict(p50_us=median(vals), p95_us=pct95(vals), total=total,
                              largest_queue=max(r["stats"][m].get("peak_queue", 0) for r in part))
        pairs = {}
        for m in MODES[:2]:
            d = [v - z for v, z in zip(ms["astar"], ms[m])]
            pairs[m] = dict(median_us=median(d), p95_us=pct95(d), wins=sum(x < 0 for x in d),
                            ties=sum(x == 0 for x in d), losses=sum(x > 0 for x in d))
            for metric in ("expanded", "assessed"):
                v = [r["stats"]["astar"].get(metric, 0) - r["stats"][m].get(metric, 0) for r in part]
                pairs[m][metric] = [sum(x < 0 for x in v), sum(x == 0 for x in v), sum(x > 0 for x in v)]
        return dict(n=len(part), plans=metrics, astar_minus=pairs)

    all_tasks = sorted({r["task"] for r in rows})
    loo = {}
    for task in all_tasks:
        keep = [r for r in rows if r["task"] != task]
        record = group(keep)["plans"]
        loo[task] = {m: record["astar"]["p95_us"] - record[m]["p95_us"] for m in MODES[:2]}
    hist = Counter()
    for r in rows:
        hist.update(r["heuristic"])
    return dict(queries=len(rows), tasks=len(all_tasks), total_worlds=sum(r["worlds"] for r in rows),
                admissibility=hist, optimum_tied=sum(r["optimum_mask_ties"] > 1 for r in rows),
                unit_mask_changes=sum(r["answer"] is not None and r["answer"][-1] != r["unit_optimum"][-1] for r in rows),
                by_status=dict(already=sum(r["answer"] is not None and r["answer"][1] == 0 for r in rows),
                               positive=sum(r["answer"] is not None and r["answer"][1] > 0 for r in rows),
                               unreachable=sum(r["answer"] is None for r in rows)),
                all=group(rows), after_shortcuts=group([r for r in rows if not r["stats"]["astar"].get("shortcut")]),
                leave_one_task_out_p95_delta_us=loo)


def main():
    data = panel()
    rows, expected = correctness(data)
    if "--verify" in sys.argv:
        times = read(HERE / "timings.json.gz")
    else:
        assert not any((HERE / f).exists() for f in ("correctness.json.gz", "timings.json.gz", "results.json"))
        times = timed(data, expected)
    res = aggregate(rows, times)
    save(HERE / "correctness.json.gz", rows)
    save(HERE / "timings.json.gz", times)
    save(HERE / "results.json", res)
    print("worlds", res["total_worlds"], "outcomes", res["by_status"], "all", res["all"], "after", res["after_shortcuts"])


if __name__ == "__main__":
    main()
