"""Evaluate preserved and excluded recommendations under joint evidence withdrawals."""
from collections import Counter
import bisect
import random
import sys
from group_rank import HERE, R70, extrema, source_mask, subsets, support, whole_blocks
from data import read, save
sys.path.insert(0, str(R70 / "necessary"))
from evaluate import rank_oracle
from ranges import bounds


def oracle(events, blocks, fixed):
    answers = {p: [[], False] for p in support(events)}
    orders = {}
    for option in subsets(((1 << len(blocks))-1) ^ fixed):
        m = source_mask(blocks, fixed | option)
        order = rank_oracle(events, m)
        orders[m] = order
        ranks = {p: i for i, p in enumerate(order, 1)}
        for p, (values, _) in answers.items():
            if p in ranks:
                values.append(ranks[p])
            else:
                answers[p][1] = True
    return {p: (min(v), max(v), absent) for p, (v, absent) in answers.items()}, orders


def examine(events, blocks, required, k):
    found, work = extrema(events, blocks, required)
    expected, orders = oracle(events, blocks, required)
    assert {p: row[:3] for p, row in found.items()} == expected
    base = source_mask(blocks, required)
    independent = bounds(events, base)
    can_lose = sure_gain = 0
    counts = Counter(windows=1, files=len(found), groups=len(blocks), events=len(events),
                     group_worlds=len(orders), independent_worlds=1 << (len(events)-base.bit_count()),
                     unique_orders=work["unique_orders"], candidate_mask_calls=work["candidate_mask_calls"])
    counts["informative_windows"] = int(any(b.bit_count() >= 2 and not (b & base) for b in blocks))
    sample = {}
    for p, (low, high, absent, best, worst) in found.items():
        assert orders[best][low-1] == orders[worst][high-1] == p
        free = independent[p]
        assert free["low"] <= low <= high <= free["high"] and free["can_be_absent"] == absent
        counts["possible"] += low <= k
        counts["guaranteed"] += high <= k and not absent
        counts["best_changed"] += low != free["low"]
        counts["worst_changed"] += high != free["high"]
        counts["illegal_independent_best_witness"] += not whole_blocks(free["best_mask"], blocks)
        counts["illegal_independent_worst_witness"] += not whole_blocks(free["worst_mask"], blocks)
        lost = free["low"] <= k < low
        gained = high <= k < free["high"] and not absent
        can_lose += lost
        sure_gain += gained
        if lost or gained:
            change = "new guarantee" if gained else "no longer possible"
            sample.setdefault(change, dict(file=p, events=events, blocks=blocks, required=required,
                                           grouped=found[p], independent=free, change=change))
    counts.update(lost_possible=can_lose, new_guarantees=sure_gain, windows_set_changed=bool(can_lose or sure_gain))
    return counts, work["max_partial_free"], sample


def consecutive(group_labels):
    masks = []
    previous = None
    for j, label in enumerate(group_labels):
        if j == 0 or label != previous:
            masks.append(0)
        masks[-1] |= 1 << j
        previous = label
    return masks


def real():
    panels = read(R70 / "focus/streams.json.gz")
    totals, record, examples = {}, [], {}
    for label in ("lite", "swe_agent"):
        for sid, episode in panels[label].items():
            ends = sorted(end for _, end, _, _ in episode["rs"])
            seq = episode["ss"]
            for stop in range(1, len(seq) + 1):
                prefix = seq[max(0, stop-16):stop]
                es = [(len(paths), paths) for _, paths in prefix]
                groups = consecutive([bisect.bisect_left(ends, t) for t, _ in prefix])
                reversed_sizes = [size for size, g in enumerate(reversed(groups)) for _ in range(g.bit_count())]
                policies = dict(between_reads=groups, reversed_sizes=consecutive(reversed_sizes),
                                singleton=[1 << i for i in range(len(es))])
                for name, bs in policies.items():
                    fixed = 1 << (len(bs)-1)
                    totals.setdefault(label, {}).setdefault(name, Counter())
                    c, h, sample = examine(es, bs, fixed, 3)
                    totals[label][name].update(c)
                    record.append(dict(panel=label, policy=name, session=sid, unit=episode["unit"], stop=stop,
                                       groups=bs, max_partial=h, counts=c))
                    if name == "between_reads":
                        for change, case in sample.items():
                            key = label + "/" + change
                            if key not in examples or len(prefix) < len(examples[key]["events"]):
                                examples[key] = dict(session=sid, stamps=[t for t, _ in prefix], **case)
    for panel, dim in totals.items():
        for policy, c in dim.items():
            selected = [r for r in record if r["panel"] == panel and r["policy"] == policy]
            c["units"] = len({r["unit"] for r in selected})
            for name in ("informative_windows", "windows_set_changed"):
                c[name + "_units"] = len({r["unit"] for r in selected if r["counts"][name]})
    return dict(panels=totals, examples=examples), record


def random_checks():
    rng = random.Random(7101)
    total = Counter()
    for _ in range(400):
        n = rng.randrange(1, 10)
        es = [(rng.choice((1, 2, 3, 5)), rng.sample(range(8), rng.randint(1, 6))) for _ in range(n)]
        count = rng.randint(1, n)
        groups = {}
        for j in range(n):
            key = rng.randrange(count)
            groups[key] = groups.get(key, 0) | (1 << j)
        bs = list(groups.values())
        required = rng.randrange(1 << len(bs))
        c, h, _ = examine(es, bs, required, rng.choice((1, 2, 3, 5)))
        total.update(c)
    return total


if __name__ == "__main__":
    verify = "--verify" in sys.argv
    facts, rows = real()
    facts["random"] = random_checks()
    save(HERE / "results.json", facts, verify)
    save(HERE / "per-window.json.gz", rows, verify)
    print(facts["panels"])
