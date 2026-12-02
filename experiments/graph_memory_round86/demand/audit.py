"""Independently audit ranked hits, window coverage and partial-identification bounds."""
from collections import Counter
from fractions import Fraction
import gzip
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
R85 = HERE.parents[1] / "graph_memory_round85"


def read(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix == ".gz" else body)


def require(ok, label):
    if not ok:
        raise ValueError(label)


def audit_one(records, given, before):
    # All event indices and reads are addressed independently of the online estimator.
    start = {step: (i, file) for i, (_, calls) in enumerate(records) for step, file in calls}
    first = {}
    never_before = []
    bins = {g: Counter() for g in ("first", "repeat")}
    for step, (index, file) in sorted(start.items()):
        group = "repeat" if file in first else "first"
        first.setdefault(file, step)
        ranks = [1 + index - j for j in range(index + 1) if file in records[j][0]]
        if group == "first" and ranks and min(ranks) > 1:
            never_before.append(file)
        for k in (1, 3, 5, 10, "all"):
            if ranks and (k == "all" or min(ranks) <= k):
                bins[group][k] += 1
    require(len(never_before) == len(set(never_before)) == given["old_first"], "distinct old-only files")
    require(max(0, len(never_before) - before) == given["old_first_lower"], "left boundary")
    for g, count in bins.items():
        total = 0
        for k, key in zip((1, 3, 5, 10, "all"), ("1", "2-3", "4-5", "6-10", "11+")):
            total += given[g + "_" + key]
            require(total == count[k], "direct window coverage")
    outcome = Counter()
    for i, (words, calls) in enumerate(records):
        if not calls:
            continue
        target = min(calls)[1]
        earlier = sorted((s, f) for s, (source, f) in start.items() if source < i)
        recent_read = list(dict.fromkeys(f for _, f in reversed(earlier)))
        recent_search = list(dict.fromkeys(f for j in range(i, -1, -1) for f in records[j][0]))
        candidates = set(recent_search + recent_read)
        # Exact rationals with index-based ordering implement the method independently.
        def position(f, pool):
            return pool.index(f) + 1 if f in pool else len(candidates) + 1

        def key(f):
            a, b = [position(f, l) for l in (recent_search, recent_read)]
            credit = sum(Fraction(1, n + 10) for n in (a, b) if n <= len(candidates))
            return -credit, a, b

        blend = sorted(candidates, key=key)
        exploratory = [f for f in recent_search if f not in words + recent_read + blend[:4]]
        variants = [words, recent_search, recent_read, blend, blend[:4] + exploratory[:1] if exploratory else blend]
        for name, result in zip(("Latest", "Search", "Read", "Blend", "Reserve"), variants):
            outcome["hit_" + name] += int(target in result[:5])
        outcome["oracle"] += int(target in candidates)
    require(all(given[k] == outcome[k] for k in
                ("hit_Latest", "hit_Search", "hit_Read", "hit_Blend", "hit_Reserve", "oracle")), "forecast audit")


def main():
    saved = {r["session"]: r for r in read(HERE / "task_metrics.json.gz")}
    visited = set()
    for folder in ("transfer", "hybrid"):
        catalog = read(R85 / folder / "catalog.json.gz")["selected"]
        ledger = read(R85 / folder / "ledger.json.gz")
        for sid, records in read(R85 / folder / "inputs.json.gz").items():
            if catalog[sid]["prior_project"]:
                continue
            require(sid in saved and sid not in visited, "panel")
            visited.add(sid)
            audit_one(records, Counter(saved[sid]["counts"]), ledger[sid]["counts"]["before_first"])
    require(visited == set(saved), "ledger coverage")
    print("Independently audited old-only files, five coverage windows and five ranked policies in",
          len(visited), "sessions.")


if __name__ == "__main__":
    main()
