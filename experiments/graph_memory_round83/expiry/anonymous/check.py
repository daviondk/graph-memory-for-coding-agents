"""Verify the address-free boundary against the sealed Guard3 and literal windows."""
import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path
from random import Random
from statistics import median

from pair import EMPTY_BOUND, PairGuard
from audit import oracle
from data import HERE, PANELS, WINDOWS, bank, fingerprint, load, save
from plans import BOTTOM, Guard3

OUT = Path(__file__).resolve().parent
SEED = 830419
FORECAST_SHA = "2950b639ad3bef88a7b227ffc864b40c8f39683c870fad74c41ca68bb628d6fd"
COUNT_KEYS = (
    "queries", "scans", "scanned_rows", "equal_checks", "bound_present",
    "inactive_address", "outdated_row", "snapshot_bytes_saved",
)


def varint_size(value):
    assert type(value) is int and value >= 0
    return max(1, (value.bit_length() + 6) // 7)


def snapshot_size(state):
    """Canonical unsigned-varint format defined by the protocol."""
    fields = [state.window, state.end, len(state.queue)]
    for paths, vote, end in state.queue:
        fields.extend((len(paths), vote.numerator, vote.denominator, end, *paths))
    fields.append(len(state.rows))
    for score, tag, path in dict.values(state.rows):
        fields.extend((path, score.numerator, score.denominator, tag))
    winners = [row[2] for row in state.winners if row is not BOTTOM]
    fields.extend((len(winners), *winners, int(state.cap[1] > 0)))
    if state.cap[1]:
        score, tag, *address = state.cap
        fields.extend((score.numerator, score.denominator, tag, *address))
    return sum(map(varint_size, fields))


def trace(paths_by_step, width, frozen=None):
    old_meter, new_meter = Counter(), Counter()
    old, pair = Guard3(width, old_meter), PairGuard(width, new_meter)
    counters = dict.fromkeys(COUNT_KEYS, 0)
    peak_old, peak_pair = snapshot_size(old), snapshot_size(pair)
    peak_files = 0
    owner = {}
    offset = 0
    expected = []
    for paths, (top, rows, _) in zip(paths_by_step, oracle(paths_by_step, width), strict=True):
        offset += len(paths)
        for index, path in enumerate(paths):
            tag = offset - index
            assert tag > 0 and tag not in owner
            owner[tag] = path
        before_old, before_pair = old_meter["full_scans"], new_meter["full_scans"]
        assert old.step(paths) == pair.step(paths) == tuple(top)
        assert old_meter["full_scans"] - before_old == new_meter["full_scans"] - before_pair
        assert old_meter["full_scan_rows"] == new_meter["full_scan_rows"]
        assert old.cap[:2] == pair.cap and len(pair.cap) == 2
        assert old.winners == pair.winners and old.rows == pair.rows == rows
        assert old.queue == pair.queue and old.end == pair.end == offset
        assert all(owner[tag] == path for _, tag, path in rows.values())
        assert all(dict.__getitem__(pair.rows, row[2]) is row
                   for row in pair.winners if row is not BOTTOM)
        outside = max((row[:2] for path, row in rows.items() if path not in top),
                      default=EMPTY_BOUND)
        assert pair.cap >= outside
        address_bytes = 0
        if old.cap[1]:
            path = old.cap[2]
            assert owner[old.cap[1]] == path
            counters["bound_present"] += 1
            counters["inactive_address"] += path not in rows
            counters["outdated_row"] += rows.get(path) != old.cap
            address_bytes = varint_size(path)
        old_size, pair_size = snapshot_size(old), snapshot_size(pair)
        assert old_size - pair_size == address_bytes
        counters["snapshot_bytes_saved"] += address_bytes
        peak_old = max(peak_old, old_size)
        peak_pair = max(peak_pair, pair_size)
        peak_files = max(peak_files, len(rows))
        expected.append(top)
    if frozen is not None:
        digest = fingerprint(expected)
        assert frozen["answers"] == {digest: expected}
        assert frozen["plans"]["Guard3"] == digest
    counters.update(queries=len(expected), scans=old_meter["full_scans"],
                    scanned_rows=old_meter["full_scan_rows"], equal_checks=new_meter["equal_checks"],
                    peak_old=peak_old, peak_pair=peak_pair, peak_files=peak_files)
    return counters


def fixtures():
    # A legitimate loose cap equal to the third row must take the conservative branch.
    old_meter, pair_meter = Counter(), Counter()
    old, pair = Guard3(4, old_meter), PairGuard(4, pair_meter)
    assert old.step((0, 1, 2, 3)) == pair.step((0, 1, 2, 3)) == (0, 1, 2)
    old.cap, pair.cap = old.winners[2], pair.winners[2][:2]
    assert old.step((0,)) == pair.step((0,)) == (0, 1, 2)
    assert old_meter["full_scans"] == pair_meter["full_scans"] == pair_meter["equal_checks"] == 1
    assert old.cap[:2] == pair.cap and old.cap[2] == 3

    # File 32 gets seventeen equal fractional votes while file 40 gets one whole one.
    fractional = [(32, *range(16))] * 17 + [(40,)]
    *_, (_, equal_rows, _) = oracle(fractional, 18)
    assert equal_rows[32][0] == equal_rows[40][0] and equal_rows[32][1] < equal_rows[40][1]
    trace(fractional, 18)
    trace([(0, 1), (2, 3), (0, 2), (1,), (0,), (0, 1), (3, 2, 1)], 3)
    rng = Random(SEED)
    checked = 0
    for _ in range(200):
        events = [tuple(rng.sample(range(21), rng.choice((1, 2, 3, 5, 17, 19))))
                  for _ in range(rng.randrange(1, 18))]
        checked += trace(events, rng.randrange(1, 9))["queries"]
    return dict(seed=SEED, random_histories=200, random_queries=checked,
                forced_equal_scans=1, equal_whole_and_fraction=True)


def summarize(traces):
    totals = {key: sum(record[key] for record in traces) for key in COUNT_KEYS}
    totals.update(sessions=len(traces),
                  peak_files=max(record["peak_files"] for record in traces),
                  peak_old=max(record["peak_old"] for record in traces),
                  peak_pair=max(record["peak_pair"] for record in traces),
                  sessions_with_lower_peak=sum(record["peak_old"] > record["peak_pair"] for record in traces),
                  median_peak_decrease=median(record["peak_old"] - record["peak_pair"] for record in traces))
    return totals


def compute():
    checks = fixtures()
    path = HERE / "forecasts.json.gz"
    assert sha256(path.read_bytes()).hexdigest() == FORECAST_SHA
    forecasts = load(path)
    cases, hashes = bank()
    assert forecasts["inputs"] == hashes and forecasts["rows"].keys() == cases.keys()
    records = {}
    for key, (panel, task, events) in cases.items():
        frozen = forecasts["rows"][key]
        assert (panel, task) == (frozen["panel"], frozen["task"])
        records[key] = {str(w): trace(events, w, frozen["windows"][str(w)]) for w in WINDOWS}
    panels = {panel: {str(w): summarize([records[key][str(w)] for key in records
                                          if cases[key][0] == panel]) for w in WINDOWS} for panel in PANELS}
    all_records = [row for windows in records.values() for row in windows.values()]
    summary = summarize(all_records)
    summary["session_windows"] = summary.pop("sessions")
    summary["session_windows_with_lower_peak"] = summary.pop("sessions_with_lower_peak")
    return {"forecasts_sha256": FORECAST_SHA, "sessions": len(records), "fixtures": checks,
            "panels": panels, "overall": summary}, records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--verify", action="store_true")
    group.add_argument("--out", type=Path, help="directory for fresh result files")
    args = parser.parse_args()
    results, rows = compute()
    for name, value in (("results.json", results), ("sessions.json.gz", rows)):
        if args.verify:
            assert load(OUT / name) == value, name
        else:
            args.out.mkdir(exist_ok=True, parents=True)
            save(args.out / name, value)
    print(results["overall"])


if __name__ == "__main__":
    main()
