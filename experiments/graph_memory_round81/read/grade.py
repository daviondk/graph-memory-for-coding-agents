"""Grade immutable call-start outputs on addressable successful reads, including cold misses."""
import argparse
from collections import Counter, defaultdict
from statistics import mean

import numpy as np

from predict import EXP, HERE, METHODS, SOURCES, load, save, sha


def ci_tasks(values):
    a = np.array(values)
    if not len(a):
        return None
    rng = np.random.default_rng(81017)
    draws = rng.choice(a, size=(10000,len(a)), replace=True)
    return list(np.quantile(draws.mean(axis=1), [.025,.975]))


def ci_projects(pairs):
    groups = defaultdict(list)
    for project, v in pairs:
        groups[project].append(v)
    a = np.array([[sum(vals),len(vals)] for _,vals in sorted(groups.items())])
    rng = np.random.default_rng(81017)
    indices = rng.integers(len(a),size=(10000,len(a)))
    sums = a[indices].sum(axis=1)
    return list(np.quantile(sums[:,0]/sums[:,1], [.025,.975]))


def tally(run, forecasts):
    episodes = load(SOURCES[run]/"episodes.json.gz")
    assert set(episodes)==set(forecasts)
    groups = {}
    coverage, reasons = Counter(), Counter()
    scored = {}
    for sid, episode in sorted(episodes.items()):
        fo = forecasts[sid]
        assert (fo["task"],fo["project"]) == (episode["task"],episode["project"])
        task = groups.setdefault(fo["task"], dict(project=fo["project"], rows=[]))
        assert task["project"]==fo["project"]
        keys = set(fo["calls"])
        assert keys == {str(r[0]) for r in episode["reads"]}
        entered = 0
        rows = []
        for start,end,ok,target in episode["reads"]:
            coverage["calls"]+=1
            if end is None or not ok or target is None:
                reason = "unclosed" if end is None else "failed" if not ok else "unresolved_address"
                coverage[reason]+=1
                continue
            entered+=1
            f = fo["calls"][str(start)]
            pool = f["pool"]
            n = len(pool)
            ranks = f["rank"]
            assert all(len(rr)==min(3,n) and len(rr)==len(set(rr)) and set(rr)<=set(pool) for rr in ranks.values())
            coverage.update({"evaluated":1,"cold":int(not n),"warm":int(bool(n)),"in_pool":int(target in pool),
                             "with_search":int(f["searches"]>0),"read_without_search":int(bool(n) and not f["searches"]),
                             "one_slot_each":min(1,n),"three_slots_each":min(3,n)})
            reasons.update([f["reason"]])
            cases = {}
            for m in METHODS:
                r = ranks[m]
                rank = r.index(target)+1 if target in r else 0
                cases[m] = [rank, int(r[:1]!=ranks["Last"][:1]), int(set(r)!=set(ranks["Last"]))]
            assert bool(cases["Correction"][1]) == (f["reason"]=="corrected")
            hit = dict(start=start, n=n, target=target, outcomes=cases)
            task["rows"].append(hit)
            rows.append(hit)
        coverage["sessions"]+=1
        coverage["sessions_without_evaluated"]+=int(entered==0)
        scored[sid] = dict(task=fo["task"], project=fo["project"], rows=rows)
    results = dict(coverage=dict(coverage), activation_reasons=dict(reasons), tasks=len(groups),
                   tasks_evaluated=sum(bool(v["rows"]) for v in groups.values()), panels={})
    for panel in ("all","warm"):
        grouped = {t:[r for r in task["rows"] if panel=="all" or r["n"]] for t,task in sorted(groups.items())}
        grouped = {t:r for t,r in grouped.items() if r}
        scopes = {}
        for k in (1,3):
            scores = {}
            task_hits = {}
            allrows = [r for rs in grouped.values() for r in rs]
            for m in METHODS:
                hit = lambda r,method: int(0<r["outcomes"][method][0]<=k)
                task_hits[m] = {t:mean(hit(r,m) for r in rs) for t,rs in grouped.items()}
                dif = [(t,task_hits[m][t]-task_hits["Last"][t]) for t in grouped]
                ds = [x for t,x in dif]
                changes = [hit(r,m)-hit(r,"Last") for r in allrows]
                scores[m] = dict(hits=sum(hit(r,m) for r in allrows), calls=len(allrows), tasks=len(grouped),
                    micro=mean(hit(r,m) for r in allrows), task_mean=mean(task_hits[m].values()),
                    changes=sum(r["outcomes"][m][1 if k==1 else 2] for r in allrows),
                    action_wins=changes.count(1), action_losses=changes.count(-1),
                    task_wins=sum(d>0 for d in ds),task_losses=sum(d<0 for d in ds), task_ties=ds.count(0),
                    delta=mean(ds), task_ci=ci_tasks(ds))
                if m=="Correction" and k==1 and panel=="all":
                    scores[m]["project_ci"]=ci_projects([(groups[t]["project"],x) for t,x in dif])
                    scores[m]["projects"]=len({groups[t]["project"] for t in grouped})
            extra={}
            for m in ("MRUInRow","MRU","Vote","LastError"):
                dif=[task_hits["Correction"][t]-task_hits[m][t] for t in grouped]
                extra[m]=dict(delta=mean(dif),ci=ci_tasks(dif))
            scopes[str(k)]=dict(methods=scores,correction_minus=extra)
        results["panels"][panel]=scopes
    per_task = {}
    for t, record in sorted(groups.items()):
        by_method = {}
        rows = record["rows"]
        warm = [r for r in rows if r["n"]]
        for m in METHODS:
            hits = [sum(0 < r["outcomes"][m][0] <= k for r in rows) for k in (1,3)]
            by_method[m] = dict(hit1=hits[0], hit3=hits[1], n=len(rows), warm=len(warm))
        per_task[t] = dict(project=record["project"], methods=by_method)
    return results,scored,per_task


def evaluate(verify):
    for rel,h in load(HERE/"seal.json").items():
        assert sha(EXP/rel)==h
    forecast = load(HERE/"predictions.json.gz")
    results, scores, per_task = {},{},{}
    for run in sorted(forecast):
        results[run],scores[run],per_task[run]=tally(run,forecast[run])
        m=results[run]["panels"]["all"]["1"]["methods"]
        print(run,results[run]["coverage"],"Last",m["Last"]["hits"],"Correction",m["Correction"])
    save(HERE/"results.json",results,verify)
    save(HERE/"scores.json.gz",scores,verify)
    save(HERE/"task-metrics.json.gz",per_task,verify)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    evaluate(cli.parse_args().verify)
