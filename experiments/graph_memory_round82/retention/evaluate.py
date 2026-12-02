"""Online protection with archive admission costs and an exact hindsight reference."""
import argparse
import gzip
import hashlib
import itertools
import json
import random
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0, str(EXP / "graph_memory_round81/protect/shortlist"))
from shortlist import requirements, literal_lists, robust_masks
from cover import protects
sys.path.insert(0, str(EXP / "graph_memory_round71/groups_external"))
from core import windows, SOURCES

POLICIES = ("MinRent", "StickyMinRent", "Myopic", "WorkFunction")
WEIGHTS = (0, 1, 4, 16)
INF = 10 ** 30


def check(ok, label):
    if not ok:
        raise ValueError(label)


def mask_prices(prices):
    costs = [0]
    for price in prices:
        costs.extend([v + price for v in costs])
    return costs


def transform(prior, prices, multiplier):
    """Min previous path cost plus a fee only for source groups entering protection."""
    values = [INF] * (1 << len(prices))
    for mask, value in prior.items():
        values[mask] = min(values[mask], value)
    for i, price in enumerate(prices):
        bit = 1 << i
        for start in range(0, len(values), 2 * bit):
            for lo in range(start, start + bit):
                hi = lo + bit
                absent, present = values[lo], values[hi]
                values[lo] = min(absent, present)
                values[hi] = min(present, absent + multiplier * price)
    return values


def prepare(w):
    groups = w["blocks"]
    events = w["events"]
    case = (events, groups[-1], groups[:-1])
    top, prices, current, rules = requirements(case, ordered=False)
    worlds = literal_lists(case)
    _, truth = robust_masks(worlds, ordered=False)
    check(tuple(top) == worlds[-1], "complete response")
    valid = [m for m in range(len(worlds)) if protects(m, rules)]
    check(valid == [m for m, ok in enumerate(truth) if ok], "independent rank oracle")
    return dict(valid=valid, prices=prices, current=current, new=events[-1][0],
                nstates=len(worlds), top=top, groups=groups)


def replay(steps, weight):
    # Prior masks include the compulsory phase and index phases by stable ordinals.
    prefix = {0: 0}
    last = dict.fromkeys(POLICIES, 0)
    totals = {p: [0, 0] for p in POLICIES}
    history = []
    back = []
    for step in steps:
        prices, valid = step["prices"], step["valid"]
        pin = 1 << len(prices)
        optional = pin - 1
        rent = mask_prices(prices)
        # When the compulsory phase grows, its old observations stay resident.
        # If a new phase starts, the previous pin becomes an optional coordinate.
        prev = {mask & optional: value for mask, value in prefix.items()}
        check(len(prev) == len(prefix), "distinct previous options")
        transformed = transform(prev, prices, weight)
        next_prefix = {}
        parents = {}
        for m in valid:
            service = rent[m] + step["current"] + weight * step["new"]
            expected, parent = min((value + weight * rent[m & ~old], old)
                                   for old, value in prev.items())
            check(expected == transformed[m], "brute-force path transition")
            next_prefix[m | pin] = service + transformed[m]
            parents[m | pin] = parent
        # The backpointer records the actual previous physical mask, including its pin.
        reverse = {old & optional: old for old in prefix}
        back.append({m: reverse[v] for m, v in parents.items()})
        record = {}
        for policy in POLICIES:
            old = last[policy]
            def key(m):
                admits = rent[m & ~old] + step["new"]
                if policy == "MinRent":
                    return rent[m], m
                if policy == "StickyMinRent":
                    return rent[m], admits, m
                if policy == "Myopic":
                    return rent[m] + weight * admits, rent[m], m
                return next_prefix[m | pin] + weight * admits, rent[m], m
            mask = min(valid, key=key)
            admitted = rent[mask & ~old] + step["new"]
            occupied = rent[mask] + step["current"]
            totals[policy][0] += occupied
            totals[policy][1] += admitted
            last[policy] = mask | pin
            record[policy] = [mask | pin, occupied, admitted]
        history.append(record)
        prefix = next_prefix
    final_mask = min(prefix, key=lambda m: (prefix[m], m))
    best = prefix[final_mask]
    totals["Offline"] = [0, 0]
    for step, prev, record in zip(reversed(steps), reversed(back), reversed(history)):
        parent = prev[final_mask]
        rent = mask_prices(step["prices"])
        optional_mask = final_mask & (len(rent) - 1)
        occupied = rent[optional_mask] + step["current"]
        admitted = rent[optional_mask & ~parent] + step["new"]
        record["Offline"] = [final_mask, occupied, admitted]
        totals["Offline"][0] += occupied
        totals["Offline"][1] += admitted
        final_mask = parent
    check(final_mask == 0 and sum(x*y for x,y in zip(totals["Offline"], (1,weight))) == best,
          "offline backtrace")
    for policy, (holding, admitted) in totals.items():
        check(holding + weight * admitted >= best, policy)
    return totals, history


def quantile(values, q):
    ix = (len(values)-1)*q
    a = int(ix)
    return values[a] + (values[min(a+1,len(values)-1)] - values[a]) * (ix-a)


def contrasts(per_task):
    result = {}
    for pair in (("Myopic","StickyMinRent"), ("WorkFunction","Myopic"), ("Myopic","Offline")):
        deltas = []
        for sessions in per_task.values():
            n = sum(q for q,_ in sessions)
            value = sum(m[pair[0]]-m[pair[1]] for _,m in sessions)/n
            deltas.append(value)
        rng = random.Random(820207)
        draws = sorted(sum(rng.choices(deltas,k=len(deltas)))/len(deltas) for _ in range(10000))
        result["-".join(pair)] = dict(mean=statistics.mean(deltas),
                                     ci=[quantile(draws,.025),quantile(draws,.975)],
                                     lower=sum(x<0 for x in deltas),higher=sum(x>0 for x in deltas))
    return result


def execute():
    rows, results = {}, {}
    for run in ("3","4"):
        counts = Counter()
        tasks = {w: defaultdict(list) for w in WEIGHTS}
        aggregates = {w: defaultdict(Counter) for w in WEIGHTS}
        for sid, records in itertools.groupby(windows(run), lambda v:v["session"]):
            sequence = list(records)
            steps = [prepare(v) for v in sequence]
            task = sequence[0]["task"]
            # The panels contain no truncation of the chronological search history.
            for k, w in enumerate(sequence,1):
                check(len(w["events"]) == k and w["stop"] == k, "whole prefix")
                if k > 1:
                    check(sequence[k-2]["events"] == w["events"][:-1], "immutable append")
            entry = dict(task=task, universe=[s["groups"] for s in steps], policies={})
            rows[run+"/"+sid] = entry
            counts.update(dict(sessions=1, searches=len(steps), phase_changes=len(steps[-1]["groups"])-1,
                               masks=sum(s["nstates"] for s in steps), safe_masks=sum(len(s["valid"]) for s in steps)))
            for weight in WEIGHTS:
                total, history = replay(steps, weight)
                entry["policies"][weight] = history
                costs = {}
                for name,(rent,admission) in total.items():
                    costs[name] = rent + weight*admission
                    aggregates[weight][name].update(dict(rent=rent,admission=admission,cost=costs[name]))
                tasks[weight][task].append((len(steps),costs))
        source=SOURCES[run]/"episodes.json.gz"
        results[run]=dict(input_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                          tasks=len(tasks[4]), counts=counts, weights=aggregates,
                          primary_and_secondary=contrasts(tasks[4]))
    return rows, results


def artifact(name, value, verify):
    path = HERE / name
    # Dump/load normalizes integer keys before sorting so both Python and JSON order are stable.
    data = (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",",":"))+"\n").encode()
    if verify:
        stored = gzip.decompress(path.read_bytes()) if path.suffix==".gz" else path.read_bytes()
        check(data==stored, name)
    else:
        path.write_bytes(gzip.compress(data,mtime=0) if path.suffix==".gz" else data)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    outcomes, summary = execute()
    artifact("decisions.json.gz",outcomes,args.verify)
    artifact("results.json",summary,args.verify)
    for panel,r in summary.items():
        print(panel,r["tasks"],dict(r["counts"]),{p:dict(v) for p,v in r["weights"][4].items()},
              r["primary_and_secondary"])
