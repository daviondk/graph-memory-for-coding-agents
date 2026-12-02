"""Verify every prefix, time the two registered rounds separately, or replay their archived results."""
import argparse
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from random import Random
from statistics import mean, median

from forecast import HERE, cases, forecast, indexed, original
from prepare import load, save


def audit(data, sealed, secondary):
    if not secondary:
        return original.audit(data,sealed)
    indexed.tests()
    counts={}
    for uid,(run,task,events) in data.items():
        archived=sealed[uid]
        review=indexed.exercise(events,archived["answers"])
        assert all(h==review["ordered_digest"] for h in archived["index_digests"].values())
        assert set(archived["index_digests"])=={"Bisect","IndexedHeap"}
        counts[uid]=dict(run=run,task=task,**review)
    return counts


def aggregate(counts,timing,secondary):
    timed=timing["rows"]
    assert counts.keys()==timed.keys()
    if secondary:
        assert timing["order_seed"]==indexed.ORDER_SEED and timing["bootstrap_seed"]==indexed.BOOT_SEED
        rng=Random(indexed.ORDER_SEED)
    else:
        assert timing["schedule_seed"]==820416 and timing["bootstrap_seed"]==820417
    names=indexed.PLANS if secondary else original.PLANS
    for uid,c in counts.items():
        t=timed[uid]
        if secondary:
            assert t["orders"]==indexed.schedule(rng)
            assert t["repeats"]==indexed.stride(t["calibration_4"])
            blocks=24
        else:
            assert t["repeats"]==min(48,max(4,ceil(8_000_000/min(t["calibration_4"].values()))))
            blocks=12
        assert set(t["blocks_ns"])==set(t["python_peak"])==set(names)
        assert all(len(times)==blocks and min(times)>0 for times in t["blocks_ns"].values())
    output={}
    for run in ("1","2"):
        ids=[u for u,c in counts.items() if c["run"]==run]
        tasks=defaultdict(Counter)
        queries=Counter()
        for u in ids:
            c, tm=counts[u],timed[u]
            task=c["task"]
            queries[task]+=c["queries" if secondary else "events"]
            for name in names:
                tasks[task][name]+=median(tm["blocks_ns"][name])/tm["repeats"]/1000
        normalized={t:{name:val/queries[t] for name,val in costs.items()}
                    for t,costs in tasks.items() if queries[t]}
        plans={}
        for name in names:
            p=dict(us_per_query=mean(r[name] for r in normalized.values()) if normalized else None,
                   python_peak_max=max((timed[u]["python_peak"][name] for u in ids),default=0))
            if secondary:
                p["peak_index"]=max((counts[u]["peak_index"][name] for u in ids),default=0)
            else:
                account=[counts[u]["plans"][name] for u in ids]
                for field in ("ops","reads","writes"):
                    p[field]=dict(sum((Counter(a[field]) for a in account),Counter()))
                p["bytes_read"]=sum(p["reads"].values())
                p["bytes_written"]=sum(p["writes"].values())
                for field in ("peak_state","peak_with_scratch"):
                    p[field]=max((a[field] for a in account),default=0)
            plans[name]=p
        if normalized:
            comparisons=({name:indexed.comparison(normalized,name) for name in ("Global","Bisect","IndexedHeap")}
                         if secondary else {"Global":original.paired(normalized,"Global","Frontier"),
                                            "Replay":original.paired(normalized,"Replay","Frontier")})
        else:
            comparisons={}
        output[run]=dict(sessions=len(ids),active_tasks=len(normalized),queries=sum(queries.values()),
                         mentions=sum(counts[u]["mentions"] for u in ids),plans=plans,
                         timed_sessions=sum(timed[u]["repeats"]*blocks*len(names) for u in ids),
                         frontier_minus=comparisons)
    return output


def run(mode,secondary,folder):
    prefix="indexed-" if secondary else ""
    paths=[folder/(prefix+n) for n in ("counts.json.gz","times.json.gz","results.json")]
    isverify=mode=="verify"
    if not isverify and any(p.exists() for p in paths):
        raise FileExistsError("Select a fresh --out directory for a new measurement.")
    if secondary and not (folder/"results.json").exists():
        raise FileNotFoundError("The registered primary measurement must precede the indexed benchmark.")
    data=cases()
    forecast(True)
    sealed=load(HERE/"forecasts.json.gz")
    counts=audit(data,sealed["rows"],secondary)
    if isverify:
        assert counts==load(paths[0])
        timing=load(paths[1])
        assert timing["inputs"]==sealed["inputs"]
    else:
        cpu,initial_cpus=original.affinity(4)
        measure=indexed.measure if secondary else original.measure
        timing=measure(data,sealed["inputs"])
        assert timing["cpu"]==cpu
        timing["available_before_pin"]=initial_cpus
        timing["requested_cpu"]=4
    result=aggregate(counts,timing,secondary)
    folder.mkdir(exist_ok=True,parents=True)
    if isverify:
        assert result==load(paths[2])
    else:
        for path,value in zip(paths,(counts,timing,result),strict=True):
            save(path,value,False)
    for r,stat in result.items():
        print(prefix or "primary",r,stat["queries"],"CPU",timing["cpu"],stat["frontier_minus"],flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode",choices=("measure","verify"))
    cli.add_argument("--indexed",action="store_true")
    cli.add_argument("--out",type=Path,default=HERE)
    args=cli.parse_args()
    run(args.mode,args.indexed,args.out)
