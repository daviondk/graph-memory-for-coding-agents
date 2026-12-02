"""Select the single-target timing panel without calculating any file ranks."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
R72 = HERE.parents[1] / "graph_memory_round72"
sys.path.insert(0, str(R72 / "slots"))
sys.path.insert(0, str(R72))
from evaluate import legal, prepare, reference, windows
from io72 import read, save


def policies(window):
    blocks = window["blocks"]
    fixed = blocks[-1]
    free = [1 << i for i in range(len(window["events"])) if not fixed & (1 << i)]
    yield "independent", fixed, free
    if window["run"] != "2":
        yield "grouped", fixed, blocks[:-1]


def variable_targets(events, fixed):
    pinned, variable = set(), set()
    for i, (_, names) in enumerate(events):
        (pinned if fixed & (1 << i) else variable).update(names)
    return pinned, variable


def select():
    cells = defaultdict(dict)
    for window in windows():
        for mode, fixed, groups in policies(window):
            if len(groups) < 2:
                continue
            band = "2-4" if len(groups) < 5 else "5-8" if len(groups) < 9 else "9-15"
            pinned, variable = variable_targets(window["events"], fixed)
            for p in sorted(variable):
                run, sid, stop = window["run"], window["session"], window["stop"]
                key = sha256(f"R73-pos|{run}|{mode}|{sid}|{stop}|{p}".encode()).hexdigest()
                cell = (run, mode, band, p in pinned)
                if sid not in cells[cell] or key < cells[cell][sid]["key"]:
                    cells[cell][sid] = dict(key=key, run=run, mode=mode, band=band, pinned=p in pinned,
                                            session=sid, stop=stop, task=window["task"], p=p,
                                            events=window["events"], fixed=fixed, groups=groups)
    return [v for _, sessions in sorted(cells.items())
            for v in sorted(sessions.values(), key=lambda row: row["key"])[:2]]


if __name__ == "__main__":
    rows = select()
    save(HERE / "timing-panel.json.gz", rows, "--verify" in sys.argv)
    print("Selected", len(rows), "queries in", len({(r['run'],r['mode'],r['band'],r['pinned']) for r in rows}), "cells")
