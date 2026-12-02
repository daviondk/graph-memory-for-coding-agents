"""Replay only causal, path-anonymized historical search and read receipts."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
import json
import random

from extract import HERE, store


def prefix(events):
    votes, tie = Counter(), {}
    for _, receipt, _, paths in events:
        for index, path in enumerate(paths):
            votes[path] += Fraction(1, len(paths))
            tie[path] = (-receipt, index)
    return tuple(sorted(votes, key=lambda p: (-votes[p], *tie[p]))[:3])


def metrics(data):
    return dict(n=len(data), new=sum(x["new"] for x in data), old=sum(x["old"] for x in data),
                wins=sum(x["new"] and not x["old"] for x in data),
                losses=sum(x["old"] and not x["new"] for x in data),
                in_new=sum(x["in_new"] for x in data), in_old=sum(x["in_old"] for x in data))


def interval(rows, cluster):
    groups = defaultdict(list)
    for row in rows:
        groups[row[cluster]].append(row)
    aggregate = [[sum(int(r["new"])-int(r["old"]) for r in group), len(group)]
                 for _, group in sorted(groups.items())]
    if len(aggregate) < 2:
        return None
    rng, values = random.Random(6801), []
    for _ in range(10000):
        chosen = rng.choices(aggregate, k=len(aggregate))
        values.append(sum(a for a, _ in chosen) / sum(n for _, n in chosen))
    values.sort()
    return [values[249], values[9749]]


def replay(bank, cluster="repo"):
    rows, counts = [], Counter()
    uniq = {}
    bytrace = []
    for r in bank:
        past = []
        seen = set()
        local = Counter()
        for event in r["events"]:
            line, receipt, kind, paths = event
            assert receipt > line
            if kind == "list":
                assert 1 <= len(paths) == len(set(paths)) <= 20
                assert not past or past[-1][1] < receipt
                past.append(event)
                continue
            assert kind == "read"
            assert not past or past[-1][1] < line
            active = past[-3:]
            newest = active[-1][3] if active else []
            oldest = active[0][3] if active else []
            pairs = []
            for idx in range(len(active)):
                remain = active[:idx] + active[idx+1:]
                filled = past[-4:-3] + remain
                nominal, refill = prefix(remain), prefix(filled)
                pairs.append([active[idx][0], list(nominal), list(refill)])
            key = (r["trace"], tuple(e[0] for e in past[-4:]))
            # Distinct repeated views of identical recent history count once here.
            if key not in seen:
                uniq[key] = (len(past)>3, sum(a!=b for _,a,b in pairs), len(pairs))
                seen.add(key)
            row = dict(repo=r["repo"], task=r["task"], trace=r["trace"], read=line,
                       events=[e[0] for e in active], reserve=past[-4][0] if len(past)>3 else None,
                       target=paths, new=bool(newest and newest[0]==paths),
                       old=bool(oldest and oldest[0]==paths), in_new=paths in newest,
                       in_old=paths in oldest, disagree=bool(newest and newest[0]!=oldest[0]),
                       pairs=pairs)
            rows.append(row)
            local["read"] += 1
            local["multiple_lists"] += len(active)>=2
            local["reserve"] += len(past)>3
            local["retractions"] += len(active)
            local["with_reserve"] += len(active) if len(past)>3 else 0
            local["prefix_changed"] += sum(a!=b for _,a,b in pairs)
        counts.update(r["counts"])
        bytrace.append({"trace":r["trace"], **local})
    groups = {"all":rows, "at_least_two":[r for r in rows if len(r["events"])>=2],
              "full":[r for r in rows if len(r["events"])==3],
              "different":[r for r in rows if r["disagree"]]}
    group_stats = {k:{**metrics(v), "projects":len({r["repo"] for r in v}),
                      "sessions":len({r["trace"] for r in v})} for k,v in groups.items()}
    group_stats["at_least_two"][cluster+"_bootstrap_95"] = interval(groups["at_least_two"], cluster)
    distinct = dict(states=len(uniq), with_reserve=sum(v[0] for v in uniq.values()),
                    changes=sum(v[1] for v in uniq.values()),
                    masks=sum(v[2] for v in uniq.values()),
                    masks_with_reserve=sum(v[2] for v in uniq.values() if v[0]))
    withdrawal = {k:sum(r.get(k,0) for r in bytrace) for k in
                  ["reserve","retractions","with_reserve","prefix_changed"]}
    withdrawal["sessions_with_reserve"] = sum(bool(r.get("reserve")) for r in bytrace)
    withdrawal["sessions_with_change"] = sum(bool(r.get("prefix_changed")) for r in bytrace)
    withdrawal["distinct_views"] = distinct
    return rows, dict(cohort_size=len(bank), observed=dict(counts), hit1=group_stats,
                      withdrawal=withdrawal, per_trace=bytrace)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    rows, report = replay(json.loads(gzip.decompress((HERE / "events.json.gz").read_bytes())))
    store("views.json.gz", rows, args.verify)
    store("results.json", report, args.verify)
    print(json.dumps({k:v for k,v in report.items() if k!='per_trace'}, indent=2))
