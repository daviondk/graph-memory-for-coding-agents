"""Reproduce the exact historical joins and the registered paired project bootstrap."""
import argparse
from collections import Counter

import numpy as np

from freeze_transfer import freeze, routes
from transfer_io import HERE, read, require, save, sessions
import grade_general


def paired(active):
    if not active:
        return dict(mean=None,ci=None,lower=0,ties=0,higher=0)
    projects = sorted({r["project"] for r in active})
    a = np.array([(r["metrics"]["PlusByte"].get("modeled_bytes",0)
                   - r["metrics"]["UniformParts"].get("modeled_bytes",0))
                  / r["demand"]["reads"] for r in active])
    ids = np.array([projects.index(r["project"]) for r in active])
    ci = None
    if len(projects)>=2:
        draws = np.random.default_rng(850315).integers(len(projects),size=(10000,len(projects)))
        counts = np.bincount(ids)[draws].sum(axis=1)
        sums = np.bincount(ids,weights=a)[draws].sum(axis=1)
        ci = list(np.quantile(sums/counts,[.025,.975]))
    return dict(mean=float(a.mean()),ci=ci,lower=int(sum(a<0)),ties=int(sum(a==0)),higher=int(sum(a>0)))


def summary(rows, meta, projection):
    active = [r for r in rows if r["demand"].get("reads",0)]
    modes = {m:{} for m in routes.MODES}
    for mode in routes.MODES:
        for field in ("metrics","pooled"):
            totals = Counter()
            for r in rows:
                totals.update(r[field][mode])
            modes[mode][field] = dict(totals)
    demand = sum((Counter(r["demand"]) for r in rows),Counter())
    counts = sum((Counter(projection[k]["counts"]) for k in meta), Counter())
    require(counts["eligible_reads"]==demand["reads"],"eligible Read denominator")
    require(len({r["task"] for r in rows})==len(rows),"one session per task and run")
    return dict(roster_sessions=len(meta),roster_tasks=len({r["task"] for r in meta.values()}),
                roster_projects=len({r["project"] for r in meta.values()}),
                included_sessions=len(rows),included_projects=len({r["project"] for r in rows}),
                active_tasks=len(active),active_projects=len({r["project"] for r in active}),
                status_counts=dict(Counter(projection[k]["status"] for k in meta)),
                trace_counts=dict(counts), source_widths=dict(sum((Counter(r["widths"]) for r in rows),Counter())),
                demand=dict(demand), modes=modes, paired=paired(active))


def grade(verify):
    if not __debug__:
        raise RuntimeError("Run without -O: R84 uses oracle assertions.")
    freeze(True)
    predictions = read(HERE/"forecasts.json.gz")
    cat = read(HERE/"catalog.json.gz")
    ledger = read(HERE/"ledger.json.gz")
    journal = {}
    for run,sid,task,project,new,rows in sessions():
        replay = grade_general.replay(rows,predictions[sid])
        d = Counter(replay["demand"])
        hist_widths = Counter(str(len(words)) for words,_ in rows)
        met,physical = {},{}
        for mode,body in replay["modes"].items():
            m = Counter(body["metrics"])
            require(m["reads"]==d["reads"] and m["rows"]+m["local_rows"]==d["answer_rows"],
                    "returned rows and reads")
            require(m["source_keys"]==8*m["rows"] and m["frames"]==16*m["sql"]
                    and m["modeled_bytes"]==m["frames"]+m["source_keys"]+m["blob_bytes"],"byte decomposition")
            require(m["sources"]==len(rows) and body["pooled"]["archive_rows"]==len(rows),"writes")
            met[mode],physical[mode] = dict(m),body["pooled"]
        require(met["PlusByte"].get("client_bytes",0)==met["UniformParts"].get("client_bytes",0),
                "equal sketch payload")
        journal[sid] = dict(task=task,project=project,run=run,new=new,widths=dict(hist_widths),
                            demand=dict(d),metrics=met,pooled=physical)
    save("task_metrics.json.gz",journal,verify)
    results = {}
    for run in cat["runs"]:
        for label in ("new","repeated","all"):
            ids = {k:v for k,v in cat["selected"].items() if v["run"]==run and
                   (label=="all" or (label=="repeated")==v["prior_project"])}
            rows = [journal[k] for k in sorted(ids) if k in journal]
            results[f"{run}/{label}"] = summary(rows,ids,ledger)
    save("results.json.gz",results,verify)
    for name,r in results.items():
        print(name,r["active_tasks"],r["active_projects"],r["demand"],r["paired"])


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    grade(cli.parse_args().verify)
