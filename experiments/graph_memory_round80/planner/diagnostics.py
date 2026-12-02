"""Post-measurement diagnostics of the registered workload, without new timings."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median

from model import CERT, HERE, PHYSICAL, study
from run import save
from workload import ROSTER


def describe(directory):
    audit = study.read(directory / "audit.json.gz")["windows"]
    timing = study.read(directory / "times.json.gz")
    windows = {w["key"]: w for w in study.read(ROSTER) if w["key"] in audit}
    old = study.read(CERT / "relative" / "audit.json.gz")
    training_widths = {
        sc: {str(k): sum(row["scenarios"][sc]["files"] == k for row in old.values() if row["family"] == "claude")
             for k in (2, 4, 8)} for sc in ("single", "changed", "all")}
    changes = defaultdict(list)
    repos = defaultdict(list)
    ideal_plans = defaultdict(Counter)
    selected_counts = defaultdict(Counter)
    for (uid, sc), ns in zip(timing["keys"], timing["ns"], strict=True):
        family = audit[uid]["family"]
        row = audit[uid]["scenarios"][sc]
        times = {m: median(times) / 1000 for m, times in ns.items()}
        key = family + "/" + sc
        ideal_plans[key][min(PHYSICAL, key=times.get)] += 1
        selected_counts[key]["files"] += len(row["paths"])
        selected_counts[key]["reachable_files"] += row["reachable"]
        if family == "moatless" and sc == "last":
            group = "changed" if row["choice"]["Cost"] != row["choice"]["Route"] else "same"
            diff = times["Cost"] - times["Route"]
            changes[group].append(diff)
            repos[windows[uid]["repo"]].append(diff)
    deletion = [mean(v for r, values in repos.items() if r != excluded for v in values) for excluded in repos]
    return {"selected_counts": selected_counts, "training_widths": training_widths, "ideal_plans": ideal_plans,
            "primary_repos": len(repos), "primary_drop_one_repo_mean_range_us": [min(deletion), max(deletion)],
            "primary_plan_changes": {g: {"queries": len(v), "mean_delta_us": mean(v), "p50_delta_us": median(v)}
                                     for g, v in changes.items()}}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, default=HERE)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    value = describe(args.out)
    save(args.out / "diagnostics.json", value, args.verify)
    print(value["primary_plan_changes"], value["primary_drop_one_repo_mean_range_us"])
