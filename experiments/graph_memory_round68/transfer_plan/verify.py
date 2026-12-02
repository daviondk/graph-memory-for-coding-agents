"""Reproduce the record-level rankings independently of the extractor and scorer."""
from collections import Counter
from math import lcm
from pathlib import Path
import gzip
import json
import sys


def load(root, name):
    p = root / name
    return json.loads(gzip.decompress(p.read_bytes()) if name.endswith(".gz") else p.read_bytes())


def ordered(events):
    unit = lcm(*(len(event[3]) for event in events))
    totals = Counter()
    for event in reversed(events):
        for path in event[3]:
            totals[path] += unit // len(event[3])
    return [p for p, _ in totals.most_common(3)]


def check(root):
    records = load(root, "events.json.gz")
    views = {(x["trace"],x["read"]):x for x in load(root,"views.json.gz")}
    outcome = load(root,"results.json")
    counts = Counter()
    seen = set()
    for trace in records:
        for call, done, kind, target in trace["events"]:
            if kind != "read":
                continue
            assert done > call
            available = sorted((e for e in trace["events"] if e[2]=="list" and e[1]<call),
                               key=lambda e:e[1])
            hot = available[-3:]
            r = views[trace["trace"],call]
            assert r["target"] == target
            assert r["events"] == [a[0] for a in hot]
            assert r["reserve"] == (available[-4][0] if len(available)>=4 else None)
            assert r["new"] == bool(hot and target==hot[-1][3][0])
            assert r["old"] == bool(hot and target==hot[0][3][0])
            assert r["in_new"] == bool(hot and target in hot[-1][3])
            assert r["in_old"] == bool(hot and target in hot[0][3])
            counts["reads"] += 1
            counts["multi"] += len(hot)>1
            counts["reserve"] += len(available)>3
            for path_event, withdrawn, filled in r["pairs"]:
                remaining = [a for a in available if a[0]!=path_event]
                assert withdrawn == ordered([a for a in hot if a[0]!=path_event])
                assert filled == ordered(remaining[-3:])
                counts["retractions"] += 1
                counts["with_reserve"] += len(available)>3
                counts["prefix_changed"] += filled != withdrawn
                if len(available)>3:
                    old_hit,new_hit=target in withdrawn,target in filled
                    counts["conditional_withdraw_hit3"] += old_hit
                    counts["conditional_refill_hit3"] += new_hit
                    counts["conditional_refill_wins"] += new_hit and not old_hit
                    counts["conditional_refill_losses"] += old_hit and not new_hit
            seen.add((trace["trace"],call))
    assert seen == set(views)
    assert counts["reads"] == outcome["hit1"]["all"]["n"]
    assert counts["multi"] == outcome["hit1"]["at_least_two"]["n"]
    assert all(counts[k]==outcome["withdrawal"][k] for k in ("reserve","retractions","with_reserve","prefix_changed"))
    print(root.name,dict(counts))


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent)
