"""Minimum event-file subgraph serving withdrawal with and without historical backfill."""
import argparse
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "incidence"))
from measure import load, ordered, write
from solve import keep_paths, oracle, solve_family, total_edges


def intervention_masks(cold, hot):
    """Bit zero in the input deletion mask means the oldest current event."""
    masks = []
    for deleted in range(1 << hot):
        kept = ((1 << hot) - 1) ^ deleted
        spare_slots = min(3 - kept.bit_count(), cold)
        recent_cold = ((1 << spare_slots) - 1) << (cold - spare_slots)
        masks.append((kept << cold, (kept << cold) | recent_cold))
    return tuple(masks)


def join(left, right, original):
    return tuple((d, tuple(p for p in paths if p in a or p in b))
                 for (d, paths), (_, a), (_, b) in zip(original, left, right, strict=True))


@lru_cache(maxsize=4096)
def options(events, cold, width):
    hot = len(events) - cold
    pairs = intervention_masks(cold, hot)
    nominal, refill = map(set, zip(*pairs, strict=True))
    family = sorted(nominal | refill)
    hot_sol = solve_family(events, width, nominal)
    refill_sol = solve_family(events, width, refill)
    both = solve_family(events, width, family)
    winners = {p for m in family for p in oracle(events, m, width)}
    # Independent cold and hot graphs are also constructed without seeing one another.
    cold_masks = {m & ((1 << cold) - 1) for m in refill}
    cold_sol = solve_family(events[:cold], width, cold_masks)
    parts = cold_sol.events + hot_sol.events[cold:]
    banks = dict(full=events, hot=hot_sol.events, refill=refill_sol.events,
                 separate_parts=parts, merged_solutions=join(hot_sol.events, refill_sol.events, events),
                 winner_union=keep_paths(events, winners), joint=both.events)
    return pairs, banks, both


def panel(folder, col):
    names = ("bank.json.gz", "spare.json.gz", "oracle.json.gz")
    bank, spare, truth = (load(folder / name) for name in names)
    seal = load(folder / "seal.json")
    assert all(sha256((folder / f).read_bytes()).hexdigest() == seal[f]["sha256"] for f in names)
    counts, methods, records = Counter(), {}, {}
    for trace, stream in sorted(bank.items()):
        previous = None
        for row, past, ref in zip(stream, spare[trace], truth[trace], strict=True):
            step, source, pool, protected, imports = row[:5]
            assert past[0] == ref[0] == step
            hot, cold = row[col + 5], past[col + 1]
            full = cold + hot
            assert not cold or len(hot) == 3
            ids = [e[0] for e in full]
            assert len(ids) == len(set(ids)) and ids == sorted(ids)
            events = tuple((d, tuple(paths)) for _, d, paths in full)
            width = min(2, max(0, min(3, pool) - protected))
            source_key = (source, pool, protected, tuple(imports), tuple(ids), events, len(cold))
            version = source_key != previous
            previous = source_key
            masks, banks, sol = options(events, len(cold), width)
            assert len(masks) == len(ref[col + 1])
            counts["states"] += 1
            counts["versions"] += version
            counts["versions_with_cold"] += bool(cold) and version
            counts["states_with_cold"] += bool(cold)
            counts["unproven_versions"] += version and not sol.exact
            counts["peak_visits"] = max(counts["peak_visits"], sol.visited)
            if version:
                records[f"{trace}/{step}"] = [width, len(cold), full, sol.events, sol.lower, sol.upper]
            for label, graph in banks.items():
                meter = methods.setdefault(label, Counter())
                if version:
                    meter["stored_edges"] += total_edges(graph)
                    meter["stored_edges_cold_versions"] += total_edges(graph) if cold else 0
                state_wrong = False
                for deleted, (mask_pair, official) in enumerate(zip(masks, ref[col + 1], strict=True)):
                    for k, (active, gold) in enumerate(zip(mask_pair, official, strict=True)):
                        prefix = oracle(graph, active, width)
                        bad = list(prefix) != gold[0][:width]
                        bad_search = list(ordered(pool, protected, prefix, ())) != gold[1]
                        bad_combined = list(ordered(pool, protected, prefix, imports)) != gold[2]
                        kind = ("withdraw", "refill")[k]
                        for scope in (("all", "single") if deleted.bit_count() == 1 else ("all",)):
                            key = f"{kind}_{scope}_"
                            meter[key+"queries"] += 1
                            meter[key+"wrong_prefix"] += bad
                            meter[key+"wrong_search_top3"] += bad_search
                            meter[key+"wrong_combined_top3"] += bad_combined
                        state_wrong |= bad or bad_search or bad_combined
                meter["wrong_states"] += state_wrong
                if label in ("full", "winner_union", "joint"):
                    assert not state_wrong
    return dict(counts=dict(counts), methods={k:dict(v) for k,v in methods.items()}), records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    facts, records = {}, {}
    for dataset, sub in (("SWE-agent",""),("Claude-Code","claude")):
        folder = HERE.parent / "event_retraction" / sub
        for col, mode in enumerate(("fresh","retained")):
            key = dataset+"-"+mode
            facts[key], records[key] = panel(folder, col)
            print(key, facts[key]["counts"], {k:(v["stored_edges"], v["wrong_states"]) for k,v in facts[key]["methods"].items()})
    write(HERE/"projection-results.json", facts, args.verify)
    write(HERE/"projection-records.json.gz", records, args.verify)


if __name__ == "__main__":
    main()
