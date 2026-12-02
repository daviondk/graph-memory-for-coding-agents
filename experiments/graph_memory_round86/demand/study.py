"""Audit previously opened versus newly encountered search addresses in R85."""
import argparse
from collections import Counter
from fractions import Fraction
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np


HERE = Path(__file__).resolve().parent
R85 = HERE.parents[1] / "graph_memory_round85"
REPO = R85.parents[1]
METHODS = ("Latest", "Search", "Read", "Blend", "Reserve")
BINS = ("1", "2-3", "4-5", "6-10", "11+", "absent")
HORIZONS = (1, 3, 5, 10)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def load(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def read_inputs():
    manifest = load(R85 / "release_sha256.json")

    def pinned(folder, name):
        path = R85 / folder / name
        key = path.relative_to(REPO).as_posix()
        require(hashlib.sha256(path.read_bytes()).hexdigest() == manifest[key], key)
        return load(path)

    reference = pinned("hybrid", "task_metrics.json.gz")
    for folder in ("transfer", "hybrid"):
        catalog = pinned(folder, "catalog.json.gz")["selected"]
        ledger = pinned(folder, "ledger.json.gz")
        data = pinned(folder, "inputs.json.gz")
        require(set(ledger) == set(catalog), "incomplete roster")
        require(set(data) == {s for s, d in ledger.items() if d["status"] == "included"},
                "eligible-session coverage")
        for sid in sorted(data):
            meta = catalog[sid]
            if meta["prior_project"]:
                continue
            run = meta["run"]
            counts = ledger[sid]["counts"]
            prior = reference[f"Spring{run}/{sid}"]
            require(prior["new"] and prior["task"] == meta["task"] and
                    prior["project"] == meta["project"], "session identity")
            require(prior["reads"] == counts["eligible_reads"] and
                    counts["before_first"] + prior["reads"] == counts.get("read_accepted", 0),
                    "recorded read coverage")
            yield sid, meta, counts, prior, data[sid]


def distinct(items):
    return list(dict.fromkeys(items))


def candidates(sources, past):
    # A forecast is issued even when no Read follows the current search.
    latest = sources[-1]
    search = distinct(file for source in reversed(sources) for file in source)
    current = set(latest)
    previous = distinct(reversed(past))
    srank = {v: i for i, v in enumerate(search, 1)}
    rrank = {v: i for i, v in enumerate(previous, 1)}
    known = set(srank) | set(rrank)

    def order(file):
        score = sum(Fraction(1, 10 + rank[file]) for rank in (srank, rrank) if file in rank)
        return -score, srank.get(file, float("inf")), rrank.get(file, float("inf"))

    blend = sorted(known, key=order)[:5]
    first = blend[:4]
    reserve = next((f for f in search if f not in current and f not in rrank and f not in first), None)
    arms = {"Latest": latest[:5], "Search": search[:5], "Read": previous[:5], "Blend": blend,
            "Reserve": first + [reserve] if reserve is not None else blend}
    require(all(len(s) <= 5 and len(s) == len(set(s)) and known.issuperset(s) for s in arms.values()),
            "invalid forecast")
    return arms, known


def bin_lag(lag):
    if lag is None:
        return "absent"
    if lag == 1:
        return "1"
    if lag <= 3:
        return "2-3"
    if lag <= 5:
        return "4-5"
    if lag <= 10:
        return "6-10"
    return "11+"


def evaluate(rows, before):
    counts = Counter()
    sources, past = [], []
    seen, last_source = set(), {}
    last_step = -1
    counts["before"] = before
    for i, (words, calls) in enumerate(rows):
        require(1 <= len(words) <= 20 and len(set(words)) == len(words), "invalid accepted grep")
        sources.append(words)
        counts["forecasts"] += 1
        for word in words:
            last_source[word] = i
        arms, known = candidates(sources, past)
        if calls:
            counts["forecast_targets"] += 1
            q = calls[0][1]
            covered = q in known
            counts["oracle"] += int(covered)
            for name in METHODS:
                hit = q in arms[name]
                counts["hit_" + name] += int(hit)
                require(not hit or covered, "upper bound violated")
            base = q in arms["Blend"]
            alternative = q in arms["Reserve"]
            counts["reserve_gains"] += int(alternative and not base)
            counts["reserve_losses"] += int(base and not alternative)
            counts["reserve_changed"] += set(arms["Reserve"]) != set(arms["Blend"])
        for step, file in calls:
            require(step > last_step, "nonchronological query starts")
            last_step = step
            lag = i - last_source[file] + 1 if file in last_source else None
            expected = [n for n, source in enumerate(reversed(sources), 1) if file in source]
            require(lag == (expected[0] if expected else None), "prefix scan mismatch")
            counts["matches"] += len(expected)
            group = "repeat" if file in seen else "first"
            counts[group + "_" + bin_lag(lag)] += 1
            counts[group] += 1
            counts["reads"] += 1
            past.append(file)
            seen.add(file)
    require(counts["first"] == len(seen), "first observed addresses")
    for group in ("first", "repeat"):
        require(sum(counts[group + "_" + b] for b in BINS) == counts[group], "partition")
    counts["old_first"] = counts["first"] - counts["first_1"] - counts["first_absent"]
    counts["old_repeat"] = counts["repeat"] - counts["repeat_1"] - counts["repeat_absent"]
    counts["old_first_lower"] = max(0, counts["old_first"] - before)
    require(counts["hit_Reserve"] - counts["hit_Blend"] == counts["reserve_gains"] - counts["reserve_losses"],
            "forecast discordance")
    return dict(counts)


def task_mean(rows, numer, denom, seed):
    active = [(r["project"], numer(r["counts"]) / r["counts"][denom])
              for r in rows if r["counts"].get(denom, 0)]
    if not active:
        return {"tasks": 0, "projects": 0, "mean": None, "ci95": None}
    values = np.array([v for _, v in active])
    projects = sorted({p for p, _ in active})
    ids = [projects.index(p) for p, _ in active]
    ci = None
    if len(projects) > 1:
        draws = np.random.default_rng(seed).integers(len(projects), size=(10000, len(projects)))
        samples = np.bincount(ids, weights=values)[draws].sum(1) / np.bincount(ids)[draws].sum(1)
        ci = list(np.quantile(samples, [.025, .975]))
    return {"tasks": len(active), "projects": len(projects), "mean": float(values.mean()), "ci95": ci}


def pool(rows):
    counts = Counter()
    for r in rows:
        counts.update(r["counts"])
    return counts


def windows(counts, group):
    total = 0
    values = {}
    for horizon, key in zip((*HORIZONS, "all"), BINS):
        total += counts[group + "_" + key]
        values[str(horizon)] = total
    require(total + counts[group + "_absent"] == counts[group], "cumulative coverage")
    return values


def summarize(rows):
    c = pool(rows)
    require(len(rows) == len({r["task"] for r in rows}), "duplicate task/run")
    strict = [r for r in rows if r["counts"]["before"] == 0]
    clean = pool(strict)
    opportunity = {}
    for field in ("old_first", "old_first_lower"):
        opportunity[field] = task_mean(rows, lambda d: d[field], "reads", 860301)
    delta = task_mean(rows, lambda d: d["hit_Reserve"] - d["hit_Blend"],
                      "forecast_targets", 860302)
    return {
        "sessions": len(rows),
        "projects": len({r["project"] for r in rows}),
        "totals": dict(c),
        "has_old_first": sum(r["counts"]["old_first"] > 0 for r in rows),
        "has_proven_old_first": sum(r["counts"]["old_first_lower"] > 0 for r in rows),
        "windows": {g: windows(c, g) for g in ("first", "repeat")},
        "B_zero": {"sessions": len(strict), "active": sum(r["counts"].get("reads", 0) > 0 for r in strict),
                   "reads": clean["reads"], "first": clean["first"], "old_first": clean["old_first"]},
        "task_weighted": opportunity,
        "forecast_delta": delta,
    }


def replication(rows, a, b):
    runs = [{r["task"]: r for r in rows if r["run"] == run and r["counts"].get("reads", 0)}
            for run in (a, b)]
    common = set(runs[0]) & set(runs[1])
    require(all(runs[0][t]["project"] == runs[1][t]["project"] for t in common), "task changed project")
    hits = [{t for t in common if by_task[t]["counts"]["old_first"]} for by_task in runs]
    return {"common_active": len(common), "left_positive": len(hits[0]), "right_positive": len(hits[1]),
            "both_positive": len(hits[0] & hits[1]), "either_positive": len(hits[0] | hits[1]),
            "both_zero": len(common - (hits[0] | hits[1]))}


def save(name, value, verify):
    path = HERE / name
    if verify:
        require(value == load(path), "archived result differs: " + name)
    else:
        blob = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode() + b"\n"
        with path.open("xb") as f:
            f.write(gzip.compress(blob, mtime=0) if path.suffix == ".gz" else blob)


def check_scenarios():
    # An unseen old target and an actually repeated old target must be counted separately.
    rec = evaluate([([1, 2], [(1, 1)]), ([3], [(2, 1), (3, 2), (4, 9)]),
                    ([10], []), ([11], [(7, 2)])], 1)
    require(rec["old_first"] == 1 and rec["old_first_lower"] == 0 and rec["old_repeat"] == 2 and
            rec["repeat_2-3"] == 1 and rec["repeat_4-5"] == 1 and rec["first_absent"] == 1,
            "left-censor and lag example")
    # Ranking at a search boundary does not change if actual or later calls change.
    prefix = [[10, 11], [1, 2, 3, 4, 5, 6]]
    ranked, _ = candidates(prefix, [])
    require(ranked["Blend"] == [1, 2, 3, 4, 5] and ranked["Reserve"] == [1, 2, 3, 4, 10],
            "single exploratory slot")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    check_scenarios()
    rows = []
    for sid, meta, counts, prior, sources in read_inputs():
        measurements = evaluate(sources, counts["before_first"])
        require(measurements.get("reads", 0) == prior["reads"] and
                measurements.get("matches", 0) == prior["answers"], "R85 reference counts")
        rows.append({"session": sid, "task": meta["task"], "project": meta["project"],
                     "run": meta["run"], "counts": measurements})
    require(len({r["session"] for r in rows}) == len(rows), "session collision")
    result = {"runs": {str(n): summarize([r for r in rows if r["run"] == n]) for n in range(4)},
              "repeat": {f"{a}/{b}": replication(rows, a, b) for a, b in ((0, 1), (2, 3))}}
    save("task_metrics.json.gz", rows, args.verify)
    save("results.json", result, args.verify)
    print("Verified" if args.verify else "Collected", len(rows), "sessions, four panels, two matched repeats.")
    for run, s in result["runs"].items():
        c = Counter(s["totals"])
        print(run, "reads", c["reads"], "first-old bounds", (c["old_first_lower"], c["old_first"]),
              "forecast decisions", c["forecast_targets"], "hits", [c["hit_" + a] for a in METHODS],
              "oracle", c["oracle"])


if __name__ == "__main__":
    main()
