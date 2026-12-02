"""Verify and time the preregistered two-by-two stream experiment and its published anchor."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import platform
from random import Random
from statistics import mean, median
import sys

from plans import BOTTOM, SCALE, HeapFraction, HeapInt, TinyFraction, TinyInt, scaled_weight

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent),str(HERE.parent/"indexed")]
import study as original
from indexes import IndexedHeap

PLANS = dict(HeapFraction=HeapFraction,HeapInt=HeapInt,TinyFraction=TinyFraction,TinyInt=TinyInt,
             PublishedHeap=IndexedHeap)
ORDER_SEED = 822905
BOOT_SEED = 822906
FACTORS = {
    "TinyInt-HeapInt":{"TinyInt":1,"HeapInt":-1},
    "TinyFraction-HeapFraction":{"TinyFraction":1,"HeapFraction":-1},
    "TinyInt-TinyFraction":{"TinyInt":1,"TinyFraction":-1},
    "HeapInt-HeapFraction":{"HeapInt":1,"HeapFraction":-1},
    "interaction":{"TinyInt":1,"HeapInt":-1,"TinyFraction":-1,"HeapFraction":1},
    "TinyInt-PublishedHeap":{"TinyInt":1,"PublishedHeap":-1},
    "HeapFraction-PublishedHeap":{"HeapFraction":1,"PublishedHeap":-1},
}


def state_rows(state,ranked):
    if isinstance(state,TinyFraction):
        refs=[r for r in state.winners if r is not BOTTOM]
        assert [r[2] for r in refs]==ranked and len(set(ranked))==len(refs)
        assert all(state.rows[r[2]] is r for r in refs)
        return state.rows.values(),len(refs)
    heap=state.heap
    assert all(heap[(i-1)//2]>=heap[i] for i in range(1,len(heap)))
    assert {p:i for i,(_,_,p) in enumerate(heap)}==state.location and len(heap)==len(state.location)
    return heap,len(heap)


def exercise(events,frozen=None,mixed=False):
    expected=original.judge(events)
    assert frozen is None or all(gold==expected for gold in frozen.values())
    states={name:plan() for name,plan in PLANS.items()}
    peaks=dict.fromkeys(PLANS,0)
    ref={}
    total=0
    for event,ranked in zip(events,expected,strict=True):
        total+=len(event)
        for i,p in enumerate(event):
            ref[p]=ref.get(p,(0,0))[0]+Fraction(1,len(event)),total-i
        for name,state in states.items():
            assert list(state.step(event))==ranked
            data,slots=state_rows(state,ranked)
            multiplier=SCALE if name in ("HeapInt","TinyInt") else 1
            assert {p:(v,t) for v,t,p in data}=={p:(v*multiplier,t) for p,(v,t) in ref.items()}
            peaks[name]=max(peaks[name],slots)
    if mixed:
        # Path 0 accumulated 17 exact residual fractions; path 1 received a single whole vote.
        vals={p:v for v,_,p in states["TinyInt"].rows.values()}
        assert type(vals[0]) is Fraction and type(vals[1]) is int and vals[0]==vals[1]==SCALE
    counts=Counter(map(len,events))
    digest=sha256(json.dumps(expected,separators=(",",":")).encode()).hexdigest()
    return dict(queries=len(events),mentions=total,widths={str(k):v for k,v in counts.items()},
                peak_files=len(ref),peak_index=peaks,ordered_digest=digest)


def fixtures():
    assert SCALE==720720
    for w in (16,17,18,19,32,37):
        val=scaled_weight(w)
        assert val==Fraction(SCALE,w) and (type(val) is int)==(SCALE%w==0)
    # Distinct filler IDs ensure that the two tied paths actually occupy the top two places.
    wide=[tuple([0,*range(100+16*i,116+16*i)]) for i in range(17)]
    for events,expected in (([(1,),*wide],[0,1]),([*wide,(1,)],[1,0])):
        assert original.judge(events)[-1][:2]==expected
        exercise(events,mixed=True)
    exercise([tuple(range(w)) for w in (1,2,3,17,18,19,32,37,5,9,17)])
    exercise([(2,1,0),(3,2,0),(1,),(2,),(3,),(0,),(3,2),(4,1),(4,),(2,0,1)])
    rng=Random(822904)
    for _ in range(180):
        events=[tuple(rng.sample(range(46),rng.choice((1,2,3,4,7,9,15,16,17,18,19,32,37))))
                for _ in range(rng.randrange(1,15))]
        exercise(events)


def audit(cases,hashes):
    fixtures()
    previous=original.load(HERE.parent/"forecasts.json.gz")
    assert previous["inputs"]==hashes and previous["rows"].keys()==cases.keys()
    counts={}
    for uid,(run,task,events) in cases.items():
        rec=previous["rows"][uid]
        assert rec["task"]==task and rec["run"]==run
        counts[uid]=dict(task=task,run=run,**exercise(events,rec["answers"]))
    assert sum(c["queries"] for c in counts.values())==886
    return counts


def sequences():
    names=list(PLANS)
    forward=[tuple(names[(i+shift)%5] for i in (0,1,4,2,3)) for shift in range(5)]
    base=forward+[row[::-1] for row in forward]
    for pos in range(5):
        assert set(Counter(row[pos] for row in base).values())=={2}
    pairs=Counter(pair for row in base for pair in zip(row,row[1:]))
    assert len(pairs)==20 and set(pairs.values())=={2}
    return base


def schedule(rng):
    ids=list(range(10))*2
    rng.shuffle(ids)
    return ids


def stride(probe):
    return min(32,max(4,ceil(4_000_000/min(probe.values()))))


def measure(cases,hashes):
    cpu,available=original.affinity()
    rng=Random(ORDER_SEED)
    orders=sequences()
    rows={}
    for uid,(_,_,events) in cases.items():
        for plan in PLANS.values():
            original.session(plan,events)
        probe={name:original.interval(plan,events,4) for name,plan in PLANS.items()}
        repeat=stride(probe)
        times={name:[] for name in PLANS}
        ids=schedule(rng)
        for i in ids:
            for name in orders[i]:
                times[name].append(original.interval(PLANS[name],events,repeat))
        peaks={name:original.allocation_peak(plan,events) for name,plan in PLANS.items()}
        rows[uid]=dict(calibration_4=probe,repeats=repeat,order=ids,blocks_ns=times,python_peak=peaks)
    return dict(cpu=cpu,available=available,python=platform.python_version(),platform=platform.platform(),
                order_seed=ORDER_SEED,bootstrap_seed=BOOT_SEED,inputs=hashes,rows=rows)


def contrast(per_task,coefs):
    diff=[sum(row[k]*v for k,v in coefs.items()) for _,row in sorted(per_task.items())]
    rng=Random(BOOT_SEED)
    n=len(diff)
    boot=sorted(sum(rng.choices(diff,k=n))/n for _ in range(10000))
    return dict(delta_us=mean(diff),ci_us=[boot[int((len(boot)-1)*q)] for q in (.025,.975)],
                negative=sum(x<0 for x in diff),positive=sum(x>0 for x in diff),zero=sum(x==0 for x in diff))


def summarize(counts,measured):
    rows=measured["rows"]
    assert rows.keys()==counts.keys() and sequences()
    rng=Random(ORDER_SEED)
    for uid in counts:
        record=rows[uid]
        assert record["order"]==schedule(rng) and record["repeats"]==stride(record["calibration_4"])
        assert set(record["blocks_ns"])==set(PLANS) and all(len(ts)==20 and min(ts)>0 for ts in record["blocks_ns"].values())
        assert set(record["python_peak"])==set(PLANS) and min(record["python_peak"].values())>0
    output={}
    for panel in ("3","4"):
        ids=[u for u,c in counts.items() if c["run"]==panel]
        costs=defaultdict(Counter)
        queries=Counter()
        widths=Counter()
        for uid in ids:
            c,r=counts[uid],rows[uid]
            task=c["task"]
            queries[task]+=c["queries"]
            widths.update({int(k):v for k,v in c["widths"].items()})
            for name,blocks in r["blocks_ns"].items():
                costs[task][name]+=median(blocks)/r["repeats"]/1000
        means={t:{key:total/queries[t] for key,total in vals.items()} for t,vals in costs.items() if queries[t]}
        plans={}
        for name in PLANS:
            peaks=[rows[uid]["python_peak"][name] for uid in ids]
            plans[name]=dict(us_per_query=mean(v[name] for v in means.values()),
                             peak_index=max(counts[uid]["peak_index"][name] for uid in ids),
                             python_peak_max=max(peaks),python_peak_median=median(peaks))
        groups={}
        for label,predicate in (("wide",lambda d:d>16),("fallback",lambda d:SCALE%d!=0)):
            subset={d:v for d,v in widths.items() if predicate(d)}
            groups[label]=dict(widths={str(k):v for k,v in subset.items()},events=sum(subset.values()),
                               mentions=sum(d*v for d,v in subset.items()))
        output[panel]=dict(sessions=len(ids),tasks=len(means),queries=sum(queries.values()),max_width=max(widths),
                           mentions=sum(counts[k]["mentions"] for k in ids),peak_files=max(counts[k]["peak_files"] for k in ids),
                           plans=plans,contrasts={name:contrast(means,coef) for name,coef in FACTORS.items()},
                           width_groups=groups,timed_sessions=sum(rows[k]["repeats"]*20*5 for k in ids))
    return output


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--measure",action="store_true")
    mode.add_argument("--verify",action="store_true")
    cli.add_argument("--out",type=Path,default=HERE)
    args=cli.parse_args()
    paths=[args.out/n for n in ("audit.json.gz","times.json.gz","results.json")]
    if args.measure and any(p.exists() for p in paths):
        cli.error("timing outputs already exist; select a new --out directory")
    cases,hashes=original.archive()
    counts=audit(cases,hashes)
    if args.measure:
        args.out.mkdir(exist_ok=True,parents=True)
        measured=measure(cases,hashes)
        result=summarize(counts,measured)
        for path,data in zip(paths,(counts,measured,result),strict=True):
            original.write(path,data)
    else:
        assert counts==original.load(paths[0])
        measured=original.load(paths[1])
        assert measured["inputs"]==hashes and measured["order_seed"]==ORDER_SEED and measured["bootstrap_seed"]==BOOT_SEED
        result=summarize(counts,measured)
        assert result==original.load(paths[2])
    for panel,r in result.items():
        print(panel,r["queries"],r["contrasts"]["TinyInt-HeapInt"])


if __name__=="__main__":
    main()
