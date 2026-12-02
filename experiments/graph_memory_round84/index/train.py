"""Calibrate the finite threshold on the original disjoint training projects only."""
import argparse
from statistics import mean

import study as s


def main(verify):
    data = s.inputs("Claude3", training=True)
    methods = {k:int(k) for k in s.CANDIDATES}
    if not verify and (s.HERE / "train_times.json.gz").exists():
        raise FileExistsError("training was already measured")
    trials = s.read("train_times.json.gz") if verify else s.measure(data, methods, 840301)
    s.inspect_journal(data, methods, 840301, trials)
    if not verify:
        s.store("train_times.json.gz", trials, False)
    times = s.task_times(data, methods, trials)
    costs = {m: mean(v.values()) for m,v in times.items()}
    best = min(methods, key=lambda m: (costs[m], -int(m)))
    projects = sorted({r["project"] for r in data.values()})
    s.store("threshold.json", {"threshold": int(best), "mean_task_us": costs, "projects": projects,
                              "tasks": len(data), "training_panel":"Claude3"}, verify)
    names = ("PROTOCOL_RU.md", "engine.py", "study.py", "train.py", "train_times.json.gz", "threshold.json")
    s.store("train_seal.json", {"files": {n:s.sha(s.HERE/n) for n in names},
                               "archive_manifest_sha256":s.sha(s.OLD/"seal.json")}, verify)
    print("Chosen finite threshold", best, costs, "on",len(data),"tasks in",len(projects),"projects")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    if not __debug__ or args.verify == args.measure:
        cli.error("choose --verify or --measure, without -O")
    main(args.verify)

