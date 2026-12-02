"""Reproduce the sealed call-start predictions and evaluate actual subsequent read addresses."""
import argparse
from collections import Counter, defaultdict
from statistics import mean
import numpy as np

from predict import ARMS, EXP, HERE, SOURCES, WIRE_BYTES, digest, forecast, independent, load, rank, store, strict_prefix

SEED = 820413


def ci(values):
    if not values:
        return None
    data = np.asarray(values, dtype=float)
    sample = np.random.default_rng(SEED).choice(data,(10000,len(data)))
    return list(np.quantile(sample.mean(axis=1),(.025,.975)))


def project_ci(pairs):
    groups = defaultdict(list)
    for project,delta in pairs:
        groups[project].append(delta)
    summaries = np.array([(sum(xs),len(xs)) for _,xs in sorted(groups.items())])
    n = len(summaries)
    ids = np.random.default_rng(SEED).integers(n,size=(10000,n))
    totals = summaries[ids].sum(axis=1)
    return list(np.quantile(totals[:,0]/totals[:,1],(.025,.975)))


def decode(sid_rows,row):
    ids = sid_rows["ids"]
    prefix = [ids[i] for i in row[5]]
    return {arm:rank(ids[code] if code != -1 else None,prefix)
            for arm,code in zip(ARMS,row[6],strict=True)}


def compare(task_counts,k,arm):
    changes, projects = [], []
    better = worse = won = lost = 0
    for _, task in sorted(task_counts.items()):
        rows = task["calls"]
        if not rows:
            continue
        local = [int(0<r["ranks"]["Reopened"]<=k)-int(0<r["ranks"][arm]<=k) for r in rows]
        won += local.count(1)
        lost += local.count(-1)
        delta = mean(local)
        changes.append(delta)
        better += delta>0
        worse += delta<0
        projects.append((task["project"],delta))
    result = dict(delta=mean(changes) if changes else None, ci=ci(changes), tasks=len(changes),
                  task_wins=better, task_losses=worse, task_ties=len(changes)-better-worse,
                  row_wins=won,row_losses=lost)
    if arm == "FreshGate" and k == 1 and changes:
        result.update(projects=len({p for p,v in projects}),project_ci=project_ci(projects))
    return result


def results(tasks, conditional):
    subset = {t:{"project":s["project"],"calls":[r for r in s["calls"] if not conditional or r["changed"]]}
              for t,s in tasks.items()}
    active = [s for s in subset.values() if s["calls"]]
    out = {}
    for k in (1,3):
        counts = {}
        for arm in ARMS:
            hits = [sum(0<r["ranks"][arm]<=k for r in s["calls"]) for s in active]
            sizes = [len(s["calls"]) for s in active]
            counts[arm] = dict(hits=sum(hits), n=sum(sizes), tasks=len(sizes),
                               macro=mean(h/n for h,n in zip(hits,sizes)) if sizes else None)
        comparisons = {arm:compare(subset,k,arm) for arm in ARMS if arm!="Reopened"}
        out[str(k)] = dict(methods=counts,reopened_minus=comparisons)
    return out


def tally(run,panel):
    episodes = load(SOURCES[run]/"episodes.json.gz")
    assert set(panel)==set(episodes)
    coverage = Counter(sessions=len(episodes))
    tasks, audit = {}, {}
    max_pending = 0
    for sid,episode in sorted(episodes.items()):
        task = tasks.setdefault(episode["task"],dict(project=episode["project"],calls=[]))
        assert task["project"]==episode["project"]
        forecasts = panel[sid]
        by_time = {f[0]:f for f in forecasts["rows"]}
        assert sorted(by_time) == sorted(s for s,_,_,_ in episode["reads"])
        audit[sid] = []
        counted = 0
        coverage["source_results"] += len(episode["search"])
        coverage["source_results_truncated"] += sum(len(ps)>16 for _,_,_,ps in episode["search"])
        for start,end,ok,target in episode["reads"]:
            f = by_time[start]
            sq,sr = strict_prefix(episode,start)
            expected = independent(sq,sr)
            order = expected["order"]
            ranks = decode(forecasts,f)
            assert f[2] == len(order) and bool(f[3]) == expected["fresh"] and bool(f[4]) == expected["supported"]
            for arm,head in zip(ARMS,expected["first"],strict=True):
                assert ranks[arm]==rank(head,order)
                assert len(ranks[arm])==min(3,len(order))
            max_pending = max(max_pending,f[7])
            coverage["starts"]+=1
            if end is None or not ok or target is None:
                reason = "unclosed" if end is None else "failed" if not ok else "unresolved"
                coverage[reason]+=1
                continue
            counted+=1
            changed = ranks["Reopened"][:1]!=ranks["FreshGate"][:1]
            read_history = sum(e is not None and e<start and good and p is not None
                               for _,e,good,p in episode["reads"])
            search_history = [ps for _,e,_,ps in episode["search"] if e<start]
            full = {p for ps in search_history for p in ps}
            full.update(p for _,e,good,p in episode["reads"] if e is not None and e<start and good and p is not None)
            coverage.update(dict(evaluated=1, cold=not order, fresh=bool(f[3]), support=bool(f[4]),
                                 changes=changed, freq_vs_recent=ranks["Reopened"][:1]!=ranks["RecentOverlap"][:1],
                                 available=target in order, outside_pool=target not in order,
                                 available_unbounded=target in full, lost_to_bounds=target in full and target not in order,
                                 result_clipped=any(len(ps)>16 for _,_,ps in sq),
                                 search_history_clipped=len(search_history)>8,read_history_clipped=read_history>8,
                                 slots1=min(1,len(order)),slots3=min(3,len(order))))
            position = {arm:(rr.index(target)+1 if target in rr else 0) for arm,rr in ranks.items()}
            task["calls"].append(dict(changed=changed,supported=bool(f[4]),fresh=bool(f[3]),ranks=position))
            audit[sid].append([start,*[position[m] for m in ARMS]])
        coverage["sessions_without_eligible"] += counted==0
    coverage["tasks"] = len(tasks)
    coverage["tasks_evaluated"] = sum(bool(t["calls"]) for t in tasks.values())
    coverage["tasks_with_support"] = sum(any(r["supported"] for r in t["calls"]) for t in tasks.values())
    coverage["tasks_with_change"] = sum(any(r["changed"] for r in t["calls"]) for t in tasks.values())
    coverage["all_start_wire_bytes"] = WIRE_BYTES*coverage["starts"]
    coverage["evaluated_wire_bytes"] = WIRE_BYTES*coverage["evaluated"]
    coverage["all_start_candidate_slots_scanned"] = 136*coverage["starts"]
    coverage["all_start_prior_head_slots_scanned"] = 8*coverage["starts"]
    coverage["peak_calls_in_flight"] = max_pending
    per_task = {}
    for t,s in tasks.items():
        rows = s["calls"]
        per_task[t] = dict(project=s["project"],n=len(rows),changes=sum(r["changed"] for r in rows),
                           supported=sum(r["supported"] for r in rows),
                           hits={arm:[sum(0<r["ranks"][arm]<=k for r in rows) for k in (1,3)] for arm in ARMS})
    return dict(coverage=dict(coverage),all=results(tasks,False),changed=results(tasks,True)),per_task,audit


def evaluate(verify):
    for rel,expected in load(HERE/"seal.json").items():
        assert digest(EXP/rel)==expected
    forecast(True)
    data = load(HERE/"predictions.json.gz")
    assert data["methods"]==list(ARMS)
    out,per_task,actions = {},{},{}
    for run,panel in data["runs"].items():
        out[run],per_task[run],actions[run] = tally(run,panel)
        print(run,out[run]["all"]["1"]["reopened_minus"]["FreshGate"])
    store(HERE/"results.json",out,verify)
    store(HERE/"task-metrics.json.gz",per_task,verify)
    store(HERE/"scored.json.gz",dict(methods=ARMS,runs=actions),verify)


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    evaluate(cli.parse_args().verify)
