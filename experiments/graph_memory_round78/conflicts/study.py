"""Replay all three published cohorts and verify each diagnosis against R77 answers."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import sys

from dual import bits, build_index, diagnose, order

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "graph_memory_round77" / "pins"
from importlib.util import module_from_spec, spec_from_file_location
spec = spec_from_file_location("r77_pins", OLD / "study.py")
pins = module_from_spec(spec)
spec.loader.exec_module(pins)

BUDGETS = ("unlimited", "minimum", "minimum_plus_one")


def subsets(mask):
    part = mask
    while part:
        yield part
        part = (part - 1) & mask
    yield 0


def summarize():
    published = {(w["family"], tuple(w["window"])): w["rows"]
                 for w in pins.read(OLD / "answers.json.gz")}
    totals = defaultdict(Counter)
    scopes = defaultdict(lambda: defaultdict(set))
    output, chosen = [], None
    cover = set()
    for family, window, task, session, events, fixed, groups, _ in pins.census():
        key = (family, tuple(window))
        if key not in published:
            continue
        cover.add(key)
        weights, cost = pins.encode_weights(events, groups)
        full = len(cost) - 1
        maps = pins.bitmap(events, fixed, groups)
        for target, base, archived in published[key]:
            axes = pins.subset_table(list(bits(base)))
            witnesses = [full ^ (bit.bit_length()-1) for bit in bits(maps[target])]
            assert min(witnesses, key=lambda m: (cost[m], *order(m))) == base
            per_budget = {}
            for name in BUDGETS:
                cap = None if name == "unlimited" else cost[base] + int(name == "minimum_plus_one")
                ref = {p: m for p,m in zip(axes,archived,strict=True)
                       if m is not None and (cap is None or cost[m] <= cap)}
                affordable = [m for m in witnesses if cap is None or cost[m] <= cap]
                traces, cores = build_index(base, affordable)
                ref_cores = sorted((p for p in axes if p not in ref and
                                    all((p^b) in ref for b in bits(p))), key=order)
                assert cores == ref_cores
                hist, delta = Counter(), Counter()
                delta.update(queries=1, all_pins=len(axes), possible=len(ref),
                             conflicts=len(cores), trace_entries=len(traces), full_witnesses=len(affordable))
                for core in cores:
                    delta[f"core_order_{core.bit_count()}"] += 1
                pair_cores = [m for m in cores if m.bit_count() <= 2]
                for p in axes:
                    inside, release = diagnose(p, traces, cores)
                    is_blocked = p not in ref
                    assert bool(inside) == is_blocked and (p^release) in ref
                    if is_blocked:
                        oracle_release = min((p^s for s in subsets(p) if s in ref), key=order)
                        assert release == oracle_release
                        assert set(inside) == {s for s in subsets(p) if s in ref_cores}
                        hist[release.bit_count()] += 1
                    if not any((p & c) == c for c in pair_cores):
                        delta["pair_allowed"] += 1
                        delta["pair_false_allow"] += int(is_blocked)
                assert sum(hist.values()) + len(ref) == len(axes)
                for distance, n in hist.items():
                    delta[f"release_distance_{distance}"] += n
                largest = max(map(int.bit_count,cores), default=0)
                bucket = (family,name)
                totals[bucket].update(delta)
                scopes[bucket]["tasks"].add(task)
                if largest >= 3:
                    scopes[bucket]["higher_order_tasks"].add(task)
                    totals[bucket]["higher_order_queries"] += 1
                totals[bucket]["largest_order"] = max(totals[bucket]["largest_order"], largest)
                per_budget[name] = dict(traces=traces, cores=cores, release_hist=dict(hist),
                                        pair_false_allow=delta["pair_false_allow"])
                if family == "claude" and name == "unlimited" and cores:
                    mask = min(c for c in cores if c.bit_count() == largest)
                    priority = (-largest, len(groups), tuple(window), target, mask)
                    if chosen is None or priority < chosen[0]:
                        rank = pins.reference(pins.prepare(events),(1<<len(events))-1).index(target)+1
                        chosen = (priority, dict(family=family, window=window, task=task,
                            target=target, initial_rank=rank, fixed=fixed, groups=groups,
                            weights=weights, events=events, base=base, core=mask, original_cost=cost[base],
                            masks=axes, answers=archived, traces=traces, cores=cores))
            output.append(dict(family=family, window=window, task=task, file=target, base=base,
                               budgets=per_budget))
    assert cover == set(published)
    results = {}
    for (fam,name),count in sorted(totals.items()):
        results.setdefault(fam,{})[name] = dict(count, **{
            k:len(v) for k,v in scopes[fam,name].items()})
    return results, output, chosen[1]


def write_or_check(path, value, verify):
    compact = path.suffix == ".gz"
    raw = (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=None if compact else 2,
                      separators=(",",":") if compact else None)+"\n").encode()
    if verify:
        old = path.read_bytes()
        assert (gzip.decompress(old) if compact else old) == raw, path.name
    else:
        path.write_bytes(gzip.compress(raw,mtime=0) if compact else raw)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    summary, rows, example = summarize()
    for path, obj in (("summary.json",summary),("diagnoses.json.gz",rows),("example.json",example)):
        write_or_check(HERE/path, obj, args.verify)
    for fam, panel in summary.items():
        print(fam, json.dumps(panel["unlimited"]))
    print("Selected core",example["core"],"window",example["window"],"file",example["target"])
