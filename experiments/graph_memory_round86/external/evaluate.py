"""Independently replay preregistered capacities on the next archived execution."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "budget"))
import sweep


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--collect", action="store_true")
    modes.add_argument("--verify", action="store_true")
    options = parser.parse_args()
    if not __debug__:
        parser.error("upstream checks require Python without -O")
    catalog = sweep.read(HERE / "catalog.json.gz")
    original = sweep.read(sweep.HYBRID_DIR / "catalog.json.gz")["selected"]
    old_bank = sweep.read(sweep.HYBRID_DIR / "inputs.json.gz")
    bank = sweep.read(HERE / "inputs.json.gz")
    receipts = sweep.read(HERE / "ledger.json.gz")
    meta = catalog["selected"]
    availability = sweep.read(HERE / "availability.json")
    run_id = availability["next_run"]
    tasksets = [{(v["task"], v["project"]) for sid,v in original.items()
                 if v["run"] == r and not v["prior_project"] and sid in old_bank} for r in (2,3)]
    allowed = tasksets[0] & tasksets[1]
    sweep.require(set(bank) == {sid for sid, v in receipts.items() if v["status"] == "included"}, "complete inclusion")
    sweep.require(set(meta) == set(receipts), "missing eligibility decisions")
    sweep.BUDGETS = (32, 128)
    sweep.SEED = 860431
    data = {}
    for sid, events in sorted(bank.items()):
        row = meta[sid]
        sweep.require(sid not in original and row["run"] == run_id and (row["task"], row["project"]) in allowed,
                      "new execution of an eligible known task")
        scores = sweep.replay(events)
        sweep.require(scores["reads"] == receipts[sid]["counts"]["eligible_reads"], "read completeness")
        data[sid] = dict(panel=f"Spring{run_id}", task=row["task"], project=row["project"], **scores)
    summary = sweep.summarize(list(data.values()))
    primary = summary["budgets"]["128"]["contrasts"]
    summary.update(run_index=run_id, bootstrap_seed=sweep.SEED, primary_success=all(
        primary[control]["ci95"][1] < 0 for control in ("InternPool", "PlusBoth")),
        prior_task_overlap=len({r["task"] for r in data.values()}),
        projection_status=dict(Counter(r["status"] for r in receipts.values())))
    sweep.persist(HERE / "task_metrics.json.gz", data, options.verify)
    sweep.persist(HERE / "results.json", summary, options.verify)
    print(summary["reads"], "reads,", summary["answers"], "matches,", summary["prefix_cap_checks"], "prefix checks.")
    for b in sweep.BUDGETS:
        cell = summary["budgets"][str(b)]
        print(b, {m:(v["sql"],v["rows"],v["blob"],v["exchange"]) for m,v in cell["methods"].items()},
              cell["contrasts"])


if __name__ == "__main__":
    main()
