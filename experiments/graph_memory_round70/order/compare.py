"""Measure the effect of freezing tie precedence at the all-active ordering."""
from collections import Counter
from fractions import Fraction
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "necessary"))
from ranges import bounds
from data import HERE as PIN, R69, read, save
from rank import allowed_masks


def analyze(events, mandatory, k, case):
    positions = {}
    supports = {}
    for j, (_, files) in enumerate(events):
        for i, p in enumerate(files):
            positions[p] = (-j, i)
            supports[p] = supports.get(p, 0) | (1 << j)
    full = (1 << len(events)) - 1
    worlds = {}
    observed = {p: [] for p in supports}
    counts = Counter(windows=1, files=len(supports))
    samples = {}
    for mask in allowed_masks(len(events), mandatory):
        scores = Counter()
        last = {}
        for j, (denom, files) in enumerate(events):
            if mask & (1 << j):
                for i, p in enumerate(files):
                    scores[p] += Fraction(1, denom)
                    last[p] = (-j, i)
        dynamic = sorted(scores, key=lambda p: (-scores[p], last[p]))
        frozen = sorted(scores, key=lambda p: (-scores[p], positions[p]))
        worlds[mask] = {p: i for i, p in enumerate(frozen, 1)}
        for i, p in enumerate(dynamic, 1):
            observed[p].append((i, worlds[mask][p]))
        counts["masks"] += 1
        if dynamic[:k] != frozen[:k]:
            counts["orders_changed"] += 1
            if set(dynamic[:k]) != set(frozen[:k]):
                counts["sets_changed"] += 1
            samples.setdefault("order", dict(case=case, mask=mask, mandatory=mandatory,
                                             dynamic=dynamic[:k], frozen=frozen[:k], events=events))
        if mask == full:
            assert dynamic == frozen

    dynamic_bounds = bounds(events, mandatory)
    for p, support in supports.items():
        static_low = worlds[mandatory | support][p]
        adverse = mandatory | (full ^ support)
        always_present = bool(mandatory & support)
        if always_present:
            static_high = worlds[adverse][p]
        else:
            static_high = max(worlds[adverse | (1 << j)][p] for j in range(len(events)) if support >> j & 1)
        low, high = dynamic_bounds[p]["low"], dynamic_bounds[p]["high"]
        pairs = observed[p]
        assert (low, high) == (min(a for a, _ in pairs), max(a for a, _ in pairs))
        assert (static_low, static_high) == (min(b for _, b in pairs), max(b for _, b in pairs))
        counts["best_changed"] += low != static_low
        counts["worst_changed"] += high != static_high
        flags = {"possible": (low <= k, static_low <= k),
                 "guaranteed": (always_present and high <= k, always_present and static_high <= k)}
        for name, (dynamic_yes, static_yes) in flags.items():
            counts["dynamic_" + name] += dynamic_yes
            counts["frozen_" + name] += static_yes
            if dynamic_yes != static_yes:
                key = name + ("_dynamic_only" if dynamic_yes else "_frozen_only")
                counts[key] += 1
                samples.setdefault(key, dict(case=case, file=p, mandatory=mandatory, events=events,
                                             dynamic=[low, high], frozen=[static_low, static_high]))
    for key in ("orders_changed", "sets_changed", "best_changed", "worst_changed", "possible", "guaranteed"):
        changed = counts[key] or counts[key + "_dynamic_only"] or counts[key + "_frozen_only"]
        counts["windows_" + key] = int(bool(changed))
    return counts, samples


def datasets():
    for panel, source in (("swe", R69 / "reachability/swe.json.gz"), ("swe-agent", R69 / "transfer/swe-agent.json.gz")):
        for sid, seq in read(source).items():
            for n in range(1, len(seq) + 1):
                es = [(d, ps) for _, d, ps in seq[max(0, n - 16):n]]
                yield panel, [sid, seq[n-1][0]], es, 1 << (len(es)-1), 3
    episodes = read(PIN / "episodes.json.gz")
    for item in read(PIN / "reads.json.gz"):
        if "mixed" in item["strata"]:
            sid, t = item["session"], item["cutoff"]
            es = [(d, ps) for event, d, ps in episodes[sid]["search"] if event < t][-16:]
            yield "mixed", [sid, t], es, item["methods"]["read"]["mask"], 3
    yield "example", "tie", [(1, [1, 2]), (1, [2, 1])], 1, 1
    rng = random.Random(70105)
    for trial in range(250):
        es = [(rng.choice((1, 2, 3, 5)), rng.sample(range(8), rng.randint(1, 8))) for _ in range(rng.randrange(1, 8))]
        yield "random", trial, es, rng.randrange(1 << len(es)), rng.choice((1, 3, 5))


def main():
    stats, examples = {}, {}
    for panel, case, es, m, k in datasets():
        counts, samples = analyze(es, m, k, case)
        stats.setdefault(panel, Counter()).update(counts)
        dest = examples.setdefault(panel, {})
        for key, example in samples.items():
            if key not in dest or len(es) < len(dest[key]["events"]):
                dest[key] = example
    for panel, counts in stats.items():
        print(panel, dict(counts))
    save(HERE / "results.json", dict(totals=stats, examples=examples), "--verify" in sys.argv)


if __name__ == "__main__":
    main()
