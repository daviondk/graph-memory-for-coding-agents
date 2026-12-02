"""Verify the frozen ranks and measured operation counts, or time the five FIFO plans in balanced blocks."""
import argparse
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
import platform
from random import Random
from statistics import mean, median
import sys
from time import perf_counter_ns

from audit import audit
from data import HERE, PANELS, R82, WINDOWS, bank, load, save
from plans import PLANS, run

sys.path.insert(0,str(R82/"stream"))
from study import affinity

ORDER_SEED=830416
BOOT_SEED=830417


def sequences():
    names=list(PLANS)
    forward=[tuple(names[(i+shift)%5] for i in (0,1,4,2,3)) for shift in range(5)]
    orders=forward+[row[::-1] for row in forward]
    assert all(set(Counter(row[j] for row in orders).values())=={2} for j in range(5))
    pairs=Counter(pair for row in orders for pair in zip(row,row[1:]))
    assert len(pairs)==20 and set(pairs.values())=={2}
    return orders


def schedule(rng):
    indices=list(range(10))
    rng.shuffle(indices)
    return indices


def repeats(probe):
    return min(20,max(3,ceil(2_800_000/min(probe.values()))))


def interval(plan,events,w,n):
    start=perf_counter_ns()
    for _ in range(n):
        run(plan,events,w)
    return perf_counter_ns()-start


def measure(cases,hashes):
    cpu,available=affinity()
    rng=Random(ORDER_SEED)
    orders=sequences()
    rows={}
    for uid,(_,_,events) in cases.items():
        by_window={}
        for w in WINDOWS:
            for plan in PLANS.values():
                run(plan,events,w)
            probe={name:interval(plan,events,w,4) for name,plan in PLANS.items()}
            n=repeats(probe)
            elapsed={name:[] for name in PLANS}
            permutation=schedule(rng)
            for order in permutation:
                for name in orders[order]:
                    elapsed[name].append(interval(PLANS[name],events,w,n))
            by_window[str(w)]=dict(calibration_4=probe,repeats=n,order=permutation,blocks_ns=elapsed)
        rows[uid]=by_window
    return dict(cpu=cpu,available=available,python=platform.python_version(),platform=platform.platform(),
                order_seed=ORDER_SEED,bootstrap_seed=BOOT_SEED,inputs=hashes,rows=rows)


def contrast(per_task,control):
    ds=[r["Guard3"]-r[control] for _,r in sorted(per_task.items())]
    rng=Random(BOOT_SEED)
    n=len(ds)
    bs=sorted(sum(rng.choices(ds,k=n))/n for _ in range(10000))
    return dict(delta_us=mean(ds),ci_us=[bs[int((len(bs)-1)*q)] for q in (.025,.975)],
                faster=sum(x<0 for x in ds),slower=sum(x>0 for x in ds),equal=sum(x==0 for x in ds))


def analyze(cases,counts,timing):
    clock=timing["rows"]
    assert clock.keys()==counts.keys()==cases.keys() and sequences()
    assert timing["order_seed"]==ORDER_SEED and timing["bootstrap_seed"]==BOOT_SEED
    rng=Random(ORDER_SEED)
    for uid in cases:
        for w in WINDOWS:
            r=clock[uid][str(w)]
            assert r["order"]==schedule(rng) and r["repeats"]==repeats(r["calibration_4"])
            assert set(r["blocks_ns"])==set(PLANS) and all(len(ts)==10 and min(ts)>0 for ts in r["blocks_ns"].values())
    report={}
    for panel in PANELS:
        uids=[k for k in cases if counts[k]["panel"]==panel]
        by_window={}
        for w in WINDOWS:
            stats=Counter()
            meters={n:Counter() for n in PLANS}
            queries=Counter()
            spent=defaultdict(Counter)
            max_files=max_occurrences=0
            for uid in uids:
                a=counts[uid]["windows"][str(w)]
                sample=clock[uid][str(w)]
                task=counts[uid]["task"]
                queries[task]+=a["queries"]
                for x in ("queries","mentions","with_expiry","differs_from_append"):
                    stats[x]+=a[x]
                stats["sessions_with_expiry"]+=a["with_expiry"]>0
                stats["timed_sessions"]+=sample["repeats"]*len(PLANS)*10
                max_files=max(max_files,a["peak_files"])
                max_occurrences=max(max_occurrences,a["peak_occurrences"])
                for name in PLANS:
                    meters[name].update(a["plans"][name])
                    spent[task][name]+=median(sample["blocks_ns"][name])/sample["repeats"]/1000
            means={t:{key:v/queries[t] for key,v in row.items()} for t,row in spent.items() if queries[t]}
            costs={n:mean(r[n] for r in means.values()) for n in PLANS}
            ci={n:contrast(means,n) for n in ("Heap","CoalescedHeap","Scan","Replay")}
            by_window[str(w)]=dict(stats=dict(stats),peak_files=max_files,peak_occurrences=max_occurrences,
                                   timed_tasks=len(means),us_per_query=costs,guard_minus=ci,
                                   operations={n:dict(c) for n,c in meters.items()})
        report[panel]=dict(sessions=len(uids),windows=by_window)
    return report


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify",action="store_true")
    mode.add_argument("--measure",action="store_true")
    cli.add_argument("--out",type=Path,default=HERE)
    args=cli.parse_args()
    files=[args.out/n for n in ("counts.json.gz","times.json.gz","results.json")]
    if args.measure and any(p.exists() for p in files):
        cli.error("timing outputs exist; choose a fresh --out directory")
    data,hashes=bank()
    checked=audit(data,hashes)
    if args.measure:
        args.out.mkdir(exist_ok=True,parents=True)
        t=measure(data,hashes)
        r=analyze(data,checked,t)
        for path,obj in zip(files,(checked,t,r),strict=True):
            save(path,obj)
    else:
        assert checked==load(files[0])
        t=load(files[1])
        assert t["inputs"]==hashes
        r=analyze(data,checked,t)
        assert r==load(files[2])
    for panel,v in r.items():
        row=v["windows"]["4"]
        print(panel,row["stats"]["queries"],row["guard_minus"]["Heap"],"refills",row["operations"]["Guard3"].get("full_scans",0))


if __name__=="__main__":
    main()
