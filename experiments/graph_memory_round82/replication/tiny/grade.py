"""Verify the independently reranked Cursor prefixes and reproduce the five-plan comparison."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from statistics import mean, median

from freeze import HERE, cases, freeze, tiny
from prepare import load, save


def audit(data,sealed):
    tiny.fixtures()
    common=load(HERE.parent/"forecasts.json.gz")["rows"]
    assert data.keys()==common.keys()==sealed.keys()
    counts={}
    for uid,(run,task,events) in data.items():
        record=sealed[uid]
        assert record["run"]==run and record["task"]==task and set(record["digests"])==set(tiny.PLANS)
        old=common[uid]
        assert (old["run"],old["task"])==(run,task)
        outcome=tiny.exercise(events,old["answers"])
        assert all(h==outcome["ordered_digest"] for h in record["digests"].values())
        counts[uid]=dict(run=run,task=task,**outcome)
    return counts


def summarize(counts,timing):
    rows=timing["rows"]
    assert counts.keys()==rows.keys()
    assert timing["order_seed"]==tiny.ORDER_SEED and timing["bootstrap_seed"]==tiny.BOOT_SEED
    order=Random(tiny.ORDER_SEED)
    assert len(tiny.sequences())==10
    for uid in counts:
        t=rows[uid]
        assert t["order"]==tiny.schedule(order) and t["repeats"]==tiny.stride(t["calibration_4"])
        assert set(t["blocks_ns"])==set(t["python_peak"])==set(tiny.PLANS)
        assert all(len(times)==20 and min(times)>0 for times in t["blocks_ns"].values())
    out={}
    for run in ("1","2"):
        ids=[u for u,c in counts.items() if c["run"]==run]
        task_cost=defaultdict(Counter)
        task_queries=Counter()
        widths=Counter()
        for u in ids:
            c, t=counts[u],rows[u]
            task=c["task"]
            task_queries[task]+=c["queries"]
            widths.update({int(w):v for w,v in c["widths"].items()})
            for name in tiny.PLANS:
                task_cost[task][name]+=median(t["blocks_ns"][name])/t["repeats"]/1000
        means={task:{n:v/task_queries[task] for n,v in costs.items()}
               for task,costs in task_cost.items() if task_queries[task]}
        plans={}
        for name in tiny.PLANS:
            peaks=[rows[u]["python_peak"][name] for u in ids]
            plans[name]=dict(us_per_query=mean(r[name] for r in means.values()),
                             peak_index=max(counts[u]["peak_index"][name] for u in ids),
                             python_peak_max=max(peaks), python_peak_median=median(peaks))
        groups={}
        for label,check in (("wide",lambda d:d>16),("fallback",lambda d:tiny.SCALE%d!=0)):
            part={w:v for w,v in widths.items() if check(w)}
            affected=sum(any(check(int(w)) for w in counts[u]["widths"]) for u in ids)
            groups[label]=dict(widths={str(w):n for w,n in sorted(part.items())},events=sum(part.values()),
                               mentions=sum(w*n for w,n in part.items()),sessions=affected)
        out[run]=dict(sessions=len(ids),tasks=len(means),queries=sum(task_queries.values()),
                      mentions=sum(w*n for w,n in widths.items()),peak_files=max(counts[u]["peak_files"] for u in ids),
                      widths={str(w):n for w,n in sorted(widths.items())},width_groups=groups,plans=plans,
                      contrasts={k:tiny.contrast(means,coef) for k,coef in tiny.FACTORS.items()},
                      timed_sessions=sum(rows[u]["repeats"]*20*5 for u in ids))
    return out


def run(mode,folder):
    verify=mode=="verify"
    paths=[folder/f for f in ("counts.json.gz","times.json.gz","results.json")]
    if not verify and any(p.exists() for p in paths):
        raise FileExistsError("Use a fresh --out directory for a new measurement.")
    freeze(True)
    sealed=load(HERE/"forecasts.json.gz")
    data=cases()
    counts=audit(data,sealed["rows"])
    if verify:
        assert counts==load(paths[0])
        timing=load(paths[1])
        assert timing["inputs"]==sealed["inputs"]
    else:
        cpu,available=tiny.original.affinity(4)
        timing=tiny.measure(data,sealed["inputs"])
        assert timing["cpu"]==cpu
        timing.update(requested_cpu=4,available_before_pin=available)
    result=summarize(counts,timing)
    if verify:
        assert load(paths[2])==result
    else:
        folder.mkdir(parents=True,exist_ok=True)
        for path,obj in zip(paths,(counts,timing,result),strict=True):
            save(path,obj,False)
    for k,r in result.items():
        print(k,r["queries"],"CPU",timing["cpu"],r["contrasts"]["TinyInt-HeapInt"],r["width_groups"]["fallback"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode",choices=("measure","verify"))
    cli.add_argument("--out",type=Path,default=HERE)
    args=cli.parse_args()
    run(args.mode,args.out)
