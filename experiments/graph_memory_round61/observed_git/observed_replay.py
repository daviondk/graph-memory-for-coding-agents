"""Replay the preserved editor sequence against one frozen historical database per issue."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from source import COORDINATES, EXP, HERE, canonical, load, save, sessions, windows

sys.path.insert(0, str(EXP / "graph_memory_round60/coverage"))
from coverage import Coverage, Hot, SketchPolicy, XOR
from block_store import BlockStore

CAPS = (1024, 4096)
METHODS = ("full", "xor", "notify")


def build(rows, db):
    identifiers = {}
    events = []
    frequency = Counter()
    for pos, (rev, paths) in enumerate(rows):
        assigned = tuple(identifiers.setdefault(path, len(identifiers)) for path in paths)
        if pos >= len(rows) - 32:
            frequency.update(assigned)
        if 2 <= len(assigned) <= 64:
            assert db.append(len(events), rev, assigned)
            events.append(assigned)
    return identifiers, events, frequency


def readers(db):
    hot = Hot()
    arms = {}
    for cap in CAPS:
        arms[cap, "full"] = SketchPolicy(db, hot, None, cap)
        arms[cap, "xor"] = SketchPolicy(db, hot, XOR, cap)
        arms[cap, "notify"] = Coverage(db, hot, cap, True)
    return arms


def replay(trace, source, identifiers, events, frequency, db, distinct_unknown):
    unknown_ids = {}
    seen = set()
    result = []
    arms = readers(db)
    paths = list(identifiers)
    prior = sorted(range(len(paths)), key=lambda k: (-frequency[k], k))
    coords = windows(trace)
    for i, (step, path, first, last) in enumerate(coords):
        known = path in identifiers
        anchor = identifiers.get(path, -1)
        if distinct_unknown and not known:
            anchor = unknown_ids.setdefault(path, len(identifiers) + len(unknown_ids))
        incident = [e for e in events if anchor in e]
        counts = Counter(k for e in incident for k in e)
        choices = [k for k in range(len(paths)) if k != anchor]
        top = sorted(choices, key=lambda k: (-counts[k], -frequency[k], k))[:8]
        expected = [(k, counts[k]) for k in top]
        row = dict(step=step, path=path, lines=[first, last], base=source["observed_path_membership"][path],
                   historical=known, incident=len(incident), repeat=path in seen,
                   rank=[[paths[k], score] for k, score in expected], arms={})
        for (cap, name), arm in arms.items():
            got, stats = arm.read(anchor, frequency, prior[:9])
            assert got == expected and arm.cache.size <= cap
            row["arms"][f"{cap}/{name}"] = {**stats, "resident": arm.cache.size}
        if i + 1 < len(coords) and (target := coords[i + 1][1]) != path:
            target_id = identifiers.get(target, -1)
            recent_only = [k for k in prior if k != anchor][:8]
            row["next"] = dict(path=target, historical=target_id >= 0, graph_hit=target_id in top,
                               recent_hit=target_id in recent_only)
        seen.add(path)
        result.append(row)
    peaks = {f"{cap}/{name}": arm.cache.inventory()["peak"] for (cap, name), arm in arms.items()}
    return dict(issue=trace["issue"], actor=trace["actor"], rows=result, peak=peaks)


def totals(group):
    counts = Counter()
    arms = {f"{cap}/{m}": Counter() for cap in CAPS for m in METHODS}
    paths = set()
    for session in group:
        counts["sessions"] += 1
        for row in session["rows"]:
            paths.add(row["path"])
            counts.update(windows=1, base_exists=int(row["base"]), historical=int(row["historical"]),
                          supported=int(row["incident"] > 0), repeat=int(row["repeat"]),
                          supported_repeat=int(row["repeat"] and row["incident"] > 0))
            if "next" in row:
                counts.update(transitions=1, target_known=int(row["next"]["historical"]),
                              graph_hits=int(row["next"]["graph_hit"]), recent_hits=int(row["next"]["recent_hit"]))
            for arm, stat in row["arms"].items():
                total = arms[arm]
                total.update(posting=stat.get("posting_bytes", 0), bodies=stat.get("body_bytes", 0),
                             calls=stat.get("posting_calls", 0) + stat.get("body_calls", 0),
                             scan_bytes=stat.get("scan_bytes", 0), scan_objects=stat.get("scan_objects", 0))
        counts["distinct_within_sessions"] += len({r["path"] for r in session["rows"]})
    for arm, total in arms.items():
        total["bytes"] = total["posting"] + total["bodies"]
        total["peak"] = max((s["peak"].get(arm, 0) for s in group), default=0)
    return dict(counts=dict(counts), paths=len(paths), arms={k: dict(v) for k,v in arms.items()})


def run(distinct_unknown=False):
    groups = sessions()
    bases = load(HERE / "sources.json")
    assert bases["coordinates_sha256"] == sha256(COORDINATES.read_bytes()).hexdigest()
    logs = []
    source_stats = {}
    with TemporaryDirectory(dir=HERE) as folder:
        for issue, traces in groups.items():
            source = load(HERE / (issue + ".json.gz"))
            assert source["lock"]["head"] == source["rows"][-1][0] == bases["bases"][issue]
            assert source["cached_object_types"] == ["commit", "tree"]
            dbpath = Path(folder) / (issue + ".sqlite")
            with closing(BlockStore(dbpath, "filelist", create=True)) as db:
                ids, events, freq = build(source["rows"], db)
            source_stats[issue] = dict(commits=len(source["rows"]), hyperedges=len(events), historical_paths=len(ids))
            for trace in traces:
                with closing(BlockStore(dbpath, "filelist")) as db:
                    assert db.next_id == len(events)
                    logs.append(replay(trace, source, ids, events, freq, db, distinct_unknown))
    result = dict(total=totals(logs), by_issue={i: totals([s for s in logs if s["issue"] == i]) for i in groups},
                  by_actor={a: totals([s for s in logs if s["actor"] == a]) for a in sorted({s["actor"] for s in logs})},
                  graphs=source_stats, exact_rank_checks=sum(len(s["rows"])*len(CAPS)*len(METHODS) for s in logs))
    return {"queries.json.gz": logs, "results.json": result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    outputs = run()
    for name, obj in outputs.items():
        if args.verify:
            assert canonical(load(HERE / name)) == canonical(obj)
        else:
            save(HERE / name, obj)
    print(outputs["results.json"]["total"])
