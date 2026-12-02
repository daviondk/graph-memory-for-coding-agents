"""Paired cold-session benchmark of two maintained indexes and both frozen stream baselines."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
from itertools import permutations
import json
from math import ceil
from pathlib import Path
import platform
from random import Random
from statistics import mean, median
import sys

from indexes import Bisect, IndexedHeap

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import study as original
from engine import Global, Frontier

PLANS = dict(Global=Global,Frontier=Frontier,Bisect=Bisect,IndexedHeap=IndexedHeap)
ORDERS = list(permutations(PLANS))
ORDER_SEED = 821813
BOOT_SEED = 821814


def structure(name,state,expected):
    """Verify every maintained row and locator off the timing path; count auxiliary index slots."""
    if name == "Bisect":
        rows = state.order
        assert sorted(rows)==rows
        assert len(rows)==len(state.by_file)==len(expected)
        assert all(state.by_file[row[2]] is row for row in rows)
        assert {path:(v,t) for v,t,path in rows}==expected
        return len(rows)
    if name == "IndexedHeap":
        heap = state.heap
        assert all(heap[(i-1)//2]>=heap[i] for i in range(1,len(heap)))
        assert {path:i for i,(_,_,path) in enumerate(heap)}==state.location
        assert len(heap)==len(state.location)==len(expected)
        assert {path:(v,t) for v,t,path in heap}==expected
        return len(state.location)
    assert state.table==expected
    return len(state.top) if name=="Frontier" else 0


def exercise(events,published=None):
    gold = original.judge(events)
    if published is not None:
        assert all(rows==gold for rows in published.values())
    states = {name:plan() for name,plan in PLANS.items()}
    peak_slots = Counter({name:0 for name in PLANS})
    expected = {}
    total = 0
    for event,ranked in zip(events,gold,strict=True):
        total += len(event)
        weight = Fraction(1,len(event))
        for i,p in enumerate(event):
            expected[p] = expected.get(p,(0,0))[0]+weight,total-i
        for name,state in states.items():
            assert list(state.step(event))==ranked
            slots = structure(name,state,expected)
            peak_slots[name] = max(peak_slots[name],slots)
    digest = sha256(json.dumps(gold,separators=(",",":")).encode()).hexdigest()
    return dict(queries=len(events),mentions=total,peak_files=len(expected),peak_index=dict(peak_slots),
                ordered_digest=digest)


def tests():
    cases = [[(i,) for i in range(n)] for n in range(1,9)]
    cases.extend([[tuple(range(8)),tuple(reversed(range(8))),*( (i,) for i in range(7,-1,-1))],
                  [(9,7),(1,3,7,9),(3,),(9,2,5),(2,5)],[(9,3)]*8])
    rng = Random(821812)
    for _ in range(160):
        cases.append([tuple(rng.sample(range(17),rng.randrange(1,10))) for _ in range(rng.randrange(1,16))])
    for events in cases:
        exercise(events)


def audit(cases,hashes):
    tests()
    published=original.load(HERE.parent/"forecasts.json.gz")
    assert published["inputs"]==hashes and published["rows"].keys()==cases.keys()
    counts={}
    for uid,(run,task,events) in cases.items():
        old=published["rows"][uid]
        assert old["run"]==run and old["task"]==task
        counts[uid] = dict(run=run,task=task,**exercise(events,old["answers"]))
    assert sum(c["queries"] for c in counts.values()) == 886
    return counts


def stride(probe):
    return min(32,max(4,ceil(4_000_000/min(probe.values()))))


def schedule(rng):
    result = list(range(len(ORDERS)))
    rng.shuffle(result)
    return result


def measure(cases,hashes):
    cpu,available=original.affinity()
    rng=Random(ORDER_SEED)
    rows={}
    for uid,(_,_,events) in cases.items():
        for plan in PLANS.values():
            original.session(plan,events)
        probe={name:original.interval(plan,events,4) for name,plan in PLANS.items()}
        repeats=stride(probe)
        times={name:[] for name in PLANS}
        orders=schedule(rng)
        for code in orders:
            for name in ORDERS[code]:
                times[name].append(original.interval(PLANS[name],events,repeats))
        peaks={name:original.allocation_peak(plan,events) for name,plan in PLANS.items()}
        rows[uid]=dict(calibration_4=probe,repeats=repeats,orders=orders,blocks_ns=times,python_peak=peaks)
    return dict(cpu=cpu,available=available,python=platform.python_version(),platform=platform.platform(),
                order_seed=ORDER_SEED,bootstrap_seed=BOOT_SEED,inputs=hashes,rows=rows)


def comparison(task_means,control):
    diffs=[row["Frontier"]-row[control] for _,row in sorted(task_means.items())]
    rng=Random(BOOT_SEED)
    n=len(diffs)
    boots=sorted(sum(rng.choices(diffs,k=n))/n for _ in range(10000))
    return dict(delta_us=mean(diffs),ci_us=[boots[int((len(boots)-1)*q)] for q in (.025,.975)],
                faster=sum(d<0 for d in diffs),slower=sum(d>0 for d in diffs),equal=sum(d==0 for d in diffs))


def summary(counts,measured):
    rows=measured["rows"]
    assert rows.keys()==counts.keys()
    rng=Random(measured["order_seed"])
    for uid in counts:
        r=rows[uid]
        assert r["orders"]==schedule(rng) and set(r["orders"])==set(range(24))
        assert r["repeats"]==stride(r["calibration_4"])
        assert set(r["blocks_ns"])==set(PLANS) and all(len(ts)==24 and min(ts)>0 for ts in r["blocks_ns"].values())
        assert set(r["python_peak"])==set(PLANS) and min(r["python_peak"].values())>0
    output={}
    for panel in ("3","4"):
        ids=[uid for uid,c in counts.items() if c["run"]==panel]
        costs=defaultdict(Counter)
        queries=Counter()
        for uid in ids:
            c,r=counts[uid],rows[uid]
            task=c["task"]
            queries[task]+=c["queries"]
            for name,times in r["blocks_ns"].items():
                costs[task][name]+=median(times)/r["repeats"]/1000
        means={t:{key:total/queries[t] for key,total in vals.items()} for t,vals in costs.items() if queries[t]}
        plans={}
        for name in PLANS:
            peaks=[rows[uid]["python_peak"][name] for uid in ids]
            plans[name]=dict(us_per_query=mean(v[name] for v in means.values()),
                             peak_index=max(counts[uid]["peak_index"][name] for uid in ids),
                             python_peak_max=max(peaks),python_peak_median=median(peaks))
        output[panel]=dict(sessions=len(ids),tasks=len(means),queries=sum(queries.values()),
                           mentions=sum(counts[k]["mentions"] for k in ids),peak_files=max(counts[k]["peak_files"] for k in ids),
                           plans=plans,frontier_minus={n:comparison(means,n) for n in ("Bisect","IndexedHeap","Global")},
                           timed_sessions=sum(rows[k]["repeats"]*24*4 for k in ids))
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify",action="store_true")
    mode.add_argument("--measure",action="store_true")
    parser.add_argument("--out",type=Path,default=HERE)
    args=parser.parse_args()
    files=[args.out/n for n in ("audit.json.gz","times.json.gz","results.json")]
    if args.measure and any(f.exists() for f in files):
        parser.error("output already exists; choose a fresh --out directory")
    cases,hashes=original.archive()
    counts=audit(cases,hashes)
    if args.measure:
        args.out.mkdir(exist_ok=True,parents=True)
        timing=measure(cases,hashes)
        results=summary(counts,timing)
        for path,data in zip(files,(counts,timing,results),strict=True):
            original.write(path,data)
    else:
        assert counts==original.load(files[0])
        timing=original.load(files[1])
        assert timing["inputs"]==hashes and timing["bootstrap_seed"]==BOOT_SEED and timing["order_seed"]==ORDER_SEED
        results=summary(counts,timing)
        assert results==original.load(files[2])
    for p,r in results.items():
        print(p,r["queries"],r["frontier_minus"])


if __name__=="__main__":
    main()
