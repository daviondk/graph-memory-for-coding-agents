"""Weighted rank-two explanations on exactly the archived R75 queries.

Run from any directory with Python 3.11+. --verify compares deterministic outputs.
"""
from collections import Counter, defaultdict
import gzip
from heapq import heappop, heappush
import json
from math import lcm
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
R75 = HERE.parents[1] / "graph_memory_round75"
sys.path.insert(0, str(R75 / "rivals"))
from rivals import key, make, policies, windows


def reference(events, fixed, groups):
    """Enumerate every legal world directly, with chronological ties and explicit costs."""
    scale = lcm(*(den for den, files in events))
    best = defaultdict(lambda: [None] * 4)
    for mask in range(1 << len(groups)):
        removed = sum(group for j, group in enumerate(groups) if mask & (1 << j))
        assert not fixed & removed
        scores, last = {}, {}
        event_count = 0
        occurrence_count = 0
        for seq, (width, paths) in enumerate(events):
            if removed & (1 << seq):
                occurrence_count += len(paths)
                event_count += 1
                continue
            for pos, path in enumerate(paths):
                scores[path] = scores.get(path, 0) + scale // width
                last[path] = (seq, -pos)
        top = sorted(scores, key=lambda p: (scores[p], last[p]), reverse=True)
        if len(top) < 2:
            continue
        options = best[top[1]]
        count = mask.bit_count()
        keys = [(count, occurrence_count, mask), (occurrence_count, count, mask),
                (count, event_count, mask), (event_count, count, mask)]
        for j, candidate in enumerate(keys):
            if options[j] is None or candidate < options[j]:
                options[j] = candidate
    return best


def dijkstra(index, target, weights, mode):
    """Each deletion mask has one additive path cost independent of deletion order."""
    source = index["moved"][target]
    fixed = index["pinned"][target]
    first = index["first"]
    second = index["second"]
    successors = index["old"] if mode == "leaders" else index["best"][target]
    heap = [(0, 0, 0)]
    seen = {0}
    popped = 0
    while heap:
        cost, count, mask = heappop(heap)
        popped += 1
        if second[mask] == target:
            return (cost, count, mask), popped
        active = index["full"] ^ mask
        if not fixed and not active & source:
            continue
        allowed = (active & source) if first[mask] == target else successors[mask]
        while allowed:
            bit = allowed & -allowed
            allowed ^= bit
            child = mask | bit
            if child not in seen:
                seen.add(child)
                heappush(heap, (cost + weights[bit.bit_length() - 1], count + 1, child))
    return None, popped


def counters(short, cheap):
    if short is None:
        return {"queries":1, "unreachable":1}
    if short[0] == 0:
        return {"queries":1, "already":1}
    gap = short[1] - cheap[0]
    extra = cheap[1] - short[0]
    assert (gap > 0) == (extra > 0)
    return dict(queries=1, changeable=1, strict=int(gap > 0), short_cost=short[1], min_cost=cheap[0],
                saved=gap, short_groups=short[0], cheap_groups=cheap[1])


def summarize(records, tasks, gaps, change_ids):
    result = {}
    for label, totals in sorted(records.items()):
        s = dict(totals)
        denom = s.get("changeable", 0)
        strict = s.get("strict", 0)
        s["strict_fraction"] = strict / denom if denom else None
        values = sorted(gaps[label])
        s["median_savings_among_strict"] = median(values) if values else None
        s["maximum_savings"] = max(values, default=0)
        s["strict_distinct"] = dict(zip(("tasks","sessions","windows"), map(len, change_ids[label])))
        result[label] = s
    def omission(proxy):
        rows = tasks[proxy]
        h = result[proxy + "/all"]
        ratios = [(h["strict"]-c["strict"])/(h["changeable"]-c["changeable"]) for c in rows.values()
                  if h["changeable"] > c["changeable"]]
        return dict(n=len(ratios), minimum=min(ratios), maximum=max(ratios),
                    maximum_single_task_strict=max(c["strict"] for c in rows.values()))
    return dict(strata=result, leave_out_task={p:omission(p) for p in tasks})


def save(name, value, verify):
    path = HERE / name
    raw = (json.dumps(value, ensure_ascii=True, sort_keys=True,
                      indent=None if path.suffix==".gz" else 2, separators=(",",":")) + "\n").encode()
    if verify:
        old = path.read_bytes()
        assert raw == (gzip.decompress(old) if path.suffix==".gz" else old), name
    else:
        path.write_bytes(gzip.compress(raw, mtime=0) if path.suffix==".gz" else raw)


def experiment():
    records = defaultdict(Counter)
    task_counts = defaultdict(lambda:defaultdict(Counter))
    changes = defaultdict(lambda: [set(), set(), set()])
    gaps = defaultdict(list)
    diagnostics = Counter()
    best_example = {}
    output = []
    r75 = json.loads(gzip.decompress((R75 / "rivals/all-queries.json.gz").read_bytes()))
    known = {(tuple(row["window"]), r[0]):r[1] for row in r75 for r in row["rows"]}
    ids = set()
    for window in windows():
        events = window["events"]
        task = window["task"]
        for mode, fixed, groups in policies(window):
            k = key(window, mode)
            index = make(events, fixed, groups)
            weights = [sum(len(paths) for pos, (_, paths) in enumerate(events) if group & (1 << pos))
                       for group in groups]
            assert all(w > 0 for w in weights)
            oracle = reference(events, fixed, groups)
            rows = []
            diagnostics.update(policy_windows=1, worlds=(1 << len(groups)))
            for p, path in enumerate(index["names"]):
                opts = oracle.get(path, [None] * 4)
                ids.add((k, path))
                assert known[k, path] == (None if opts[0] is None else opts[0][0])
                found, pops = dijkstra(index, p, weights, "rivals")
                control, baseline = dijkstra(index, p, weights, "leaders")
                assert found == control == opts[1], (k, path, found, control, opts)
                diagnostics.update(queries=1, rivals_pops=pops, leaders_pops=baseline,
                                   fewer=int(pops < baseline), more=int(pops > baseline), same=int(pops == baseline))
                for proxy, s, c in (("occurrences", opts[0], opts[1]), ("events", opts[2], opts[3])):
                    cnt = counters(s,c)
                    task_counts[proxy][task].update(cnt)
                    for suffix in ("all", mode, "run" + window["run"] + "/" + mode):
                        label = proxy + "/" + suffix
                        records[label].update(cnt)
                        if cnt.get("strict"):
                            gaps[label].append(cnt["saved"])
                            for subset, id_ in zip(changes[label], (task, (window["run"], window["session"]),
                                (window["run"], window["session"], window["stop"]))):
                                subset.add(id_)
                    if cnt.get("strict"):
                        order = (-cnt["saved"], k, path)
                        if proxy not in best_example or order < best_example[proxy][0]:
                            best_example[proxy] = (order, dict(window=k, task=task, file=path, events=events,
                                fixed_event_mask=fixed, optional_event_masks=groups, occurrence_costs=weights,
                                group_first=s, cost_first=c))
                rows.append([path, *(None if o is None else o[2] for o in opts),
                             None if opts[0] is None else opts[0][1], None if found is None else found[0],
                             None if opts[2] is None else opts[2][1], None if opts[3] is None else opts[3][0],
                             pops, baseline])
            output.append(dict(window=k, task=task, weights=weights, rows=rows))
    assert ids == set(known)
    assert diagnostics["queries"] == 30071 and diagnostics["worlds"] == 167444
    totals = summarize(records, task_counts, gaps, changes)
    totals["search"] = diagnostics
    totals["row_fields"] = ["file","shortest_occ_mask","cheapest_occ_mask","shortest_event_mask",
                            "cheapest_event_mask","shortest_occ_cost","cheapest_occ_cost","shortest_event_cost",
                            "cheapest_event_cost","rivals_pops","leaders_pops"]
    return totals, output, {s: pair[1] for s,pair in best_example.items()}


if __name__ == "__main__":
    totals, results, example = experiment()
    verify = "--verify" in sys.argv
    save("results.json", totals, verify)
    save("queries.json.gz", results, verify)
    save("examples.json", example, verify)
    print(totals["strata"]["occurrences/all"], totals["strata"]["events/all"], totals["search"], flush=True)
