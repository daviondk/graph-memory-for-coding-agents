"""Replay four held-out panels. Verification recomputes routes, storage and statistics without a clock."""
import argparse
from collections import Counter, defaultdict
import gc
from statistics import median, mean
import time

import numpy as np
from engine import Archive
import study as s


def tail_run(data, methods, seed):
    trials = []
    gc.disable()
    try:
        # A complete four-arm Latin square; every arm occupies each execution position once.
        for names, tasks in s.schedule(data, methods, seed)[:4]:
            row = {"order": names, "tasks": tasks, "methods": {}}
            for m in names:
                db = Archive(methods[m])
                obs = {}
                for t in tasks:
                    obs[t], _ = db.run(data[t], event_timing=True)
                db.close()
                row["methods"][m] = obs
            trials.append(row)
    finally:
        gc.enable()
    return trials


def paired(data, times, left, right):
    ids = sorted(data)
    delta = {i: times[left][i]-times[right][i] for i in ids}
    groups = defaultdict(list)
    for i in ids:
        groups[data[i]["project"]].append(delta[i])
    projects = sorted(groups)
    n = len(projects)
    sampled = np.random.default_rng(840303).integers(0,n,(10000,n))
    sums = np.array([sum(groups[p]) for p in projects])
    sizes = np.array([len(groups[p]) for p in projects])
    values = sums[sampled].sum(axis=1)/sizes[sampled].sum(axis=1)
    return {"mean_us": mean(delta.values()), "ci95_us": np.quantile(values,[.025,.975]).tolist(),
            "wins": sum(v<0 for v in delta.values()), "losses": sum(v>0 for v in delta.values()),
            "ties": sum(v==0 for v in delta.values()), "projects":n, "tasks":len(ids)}


def collective(data):
    counts, widths, levels = Counter(), Counter(), Counter()
    for task in data.values():
        nr = 0
        for _,words,queries in task["groups"]:
            d = len(words)
            widths[d] += 1
            levels[len(queries)] += 1
            counts["sources"] += 1
            counts["requests"] += len(queries)
            counts["unqueried"] += not queries
            counts["empty"] += not d
            nr += len(queries)
        counts["tasks_without_queries"] += not nr
        counts["tasks_without_sources"] += not task["groups"]
    return {"tasks":len(data),"projects":len({t["project"] for t in data.values()}), **dict(counts),
            "width_histogram":{str(k):v for k,v in sorted(widths.items())},
            "reads_per_source":{str(k):v for k,v in sorted(levels.items())}}


def check_costs(data, methods, measured):
    for m, mode in methods.items():
        expected = Counter()
        for row in data.values():
            for _, words, queries in row["groups"]:
                d, n = len(words), len(queries)
                indexed = d and (mode == "Eager" or isinstance(mode, int) and n > mode)
                expected["postings"] += d if indexed else 0
                expected["indexed_sources"] += bool(indexed)
                expected["client_bytes"] += (4*d if mode == "Local" else 4*(d-1) if indexed else 0)
                for j,q in enumerate(queries):
                    if d and mode != "Local":
                        if mode == "Eager" or isinstance(mode,int) and j > mode:
                            expected["index_reads"] += 1
                            expected["returned_ordinals"] += q in words
                        else:
                            expected["archive_reads"] += 1
                            expected["driver_blob_bytes"] += 4*d
        for name,val in expected.items():
            group = measured[m]["storage"] if name in ("postings","indexed_sources","client_bytes") else measured[m]["operations"]
            assert val == group.get(name,0), (m,name,val,group)


def page_range(data, methods, trials):
    seen = {m:[] for m in methods}
    for trial in trials:
        for name, mode in methods.items():
            db = Archive(mode)
            for t in trial["tasks"]:
                db.run(data[t])
            seen[name].append(db.bytes())
            db.close()
    return seen


def summarize(data, methods, seed, trials, tails):
    s.inspect_journal(data, methods, seed, trials)
    assert len(tails) == 4
    for row,(names,tasks) in zip(tails,s.schedule(data,methods,seed+1000)[:4],strict=True):
        assert row["tasks"] == tasks and row["order"] == names and set(row["methods"]) == set(methods)
        for t in tasks:
            n = sum(len(qs) for _,_,qs in data[t]["groups"])
            for name in methods:
                log = row["methods"][name][t]
                assert len(log) == n and all(type(v) is int and v>0 for v in log)
    measured = s.audit(data, methods)
    check_costs(data, methods, measured)
    times = s.task_times(data,methods,trials)
    pages = page_range(data, methods, trials)
    for m in methods:
        ns = [v for trial in tails for vals in trial["methods"][m].values() for v in vals]
        measured[m].update({"avg_task_us":mean(times[m].values()),"median_task_us":median(times[m].values()),
            "request_p95_us":float(np.quantile(ns,.95))/1000,"raw_latency_observations":len(ns),
            "panel_with_open_close_median_us":median(row["methods"][m]["all_ns"] for row in trials)/1000,
            "outside_tasks_median_us":median(row["methods"][m]["all_ns"]-sum(row["methods"][m]["tasks_ns"].values())
                                             for row in trials)/1000, "final_pages_bytes_by_order":pages[m]})
    return {"coverage":collective(data), "methods":measured,
            "deferred_minus":{b:paired(data,times,"Deferred",b) for b in methods if b!="Deferred"}}


def main(verify):
    seal = s.read("train_seal.json")
    assert s.sha(s.OLD/"seal.json") == seal["archive_manifest_sha256"]
    assert all(s.sha(s.HERE/f)==h for f,h in seal["files"].items())
    training = s.read("threshold.json")
    methods = {"Deferred":training["threshold"],"Never":"Never","Eager":"Eager","Local":"Local"}
    if not verify and any((s.HERE/n).exists() for n in ("test_times.json.gz","read_times.json.gz","results.json","environment.json")):
        raise FileExistsError("held-out outputs already exist")
    data = {panel:s.inputs(panel) for panel in s.PANELS}
    assert all(not set(training["projects"]) & {r["project"] for r in recorded.values()} for recorded in data.values())
    if verify:
        trials, tails = s.read("test_times.json.gz"), s.read("read_times.json.gz")
    else:
        trials, tails = {}, {}
        for j,p in enumerate(s.PANELS):
            trials[p] = s.measure(data[p], methods, 840302+j)
            tails[p] = tail_run(data[p], methods, 841302+j)
        s.store("test_times.json.gz",trials,False)
        s.store("read_times.json.gz",tails,False)
        s.store("environment.json",s.environment(),False)
    result = {p:summarize(data[p],methods,840302+j,trials[p],tails[p]) for j,p in enumerate(s.PANELS)}
    s.store("results.json",result,verify)
    for p,r in result.items():
        print(p, "Deferred-Never",r["deferred_minus"]["Never"], "Deferred-Eager", r["deferred_minus"]["Eager"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--verify", action="store_true")
    args=cli.parse_args()
    if not __debug__ or args.verify==args.measure:
        cli.error("choose --verify or --measure, without -O")
    main(args.verify)

