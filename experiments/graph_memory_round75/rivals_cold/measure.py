"""Reproduce answers and the summary, or run one matched three-plan timing block."""
import argparse
from collections import Counter
import gc
import gzip
import json
import platform
import random
from statistics import median
import sys
import time

import psutil
from search import HERE, COLD, query
sys.path.insert(0,str(COLD))
from bench import pct, seq
from panel75 import digest
from plans import verify


ARMS = ("cardinality","directed","min_pair")
ROSTER = "cf34dd3bfb19b11ad9de006a95047ccaab5697bb57f5c22efecb16551cdeaf4c"


def load(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def save(path, data):
    if path.suffix==".gz":
        encoded = gzip.compress(json.dumps(data,sort_keys=True,separators=(",",":")).encode(),mtime=0)
    else:
        encoded = (json.dumps(data,sort_keys=True,indent=2)+"\n").encode()
    with path.open("xb") as file:
        file.write(encoded)


def load_panel():
    path = COLD/"roster.json.gz"
    assert digest(path.read_bytes())==ROSTER
    panel=load(path)
    assert len({w["sha"] for w in panel})==len(panel)==76
    return panel


def check_pair(state, ahead, active, selected):
    # Independent exhaustive pair-order specification, evaluated outside timing.
    ordered = sorted((value,addr) for addr,value in enumerate(state.keys) if value>state.keys[state.p])
    assert ahead==[addr for _,addr in reversed(ordered)]
    best = None
    for i,first in enumerate(ahead):
        for j in range(i+1,len(ahead)):
            second = ahead[j]
            merged = active & (state.movable[first]|state.movable[second])
            cand = (merged.bit_count(),i,j)
            if best is None or cand<best:
                best=cand
                witness=first,second,merged
    assert selected==witness


def warm(panel):
    records=[]
    original={r["sha"]:r for r in load(COLD/"correctness.json.gz")}
    for w in panel:
        answers, counters={}, {}
        for arm in ARMS:
            stats = Counter()
            ans = query(*seq(w),arm,stats,check_pair)
            answers[arm] = ans
            counters[arm] = dict(stats)
        distance = verify(w,answers)
        frozen = original[w["sha"]]
        assert all(answers[a]==frozen["masks"][a] for a in ARMS[:2])
        assert distance==frozen["distance"]
        row={key:w[key] for key in ("sha","task","run","session","stop","mode","gband","target")}
        records.append(dict(row,groups=len(w["groups"]),shortcut=frozen["shortcut"],
                            distance=distance,masks=answers,stats=counters))
    return records


def summary(rows, times):
    grouped = {r["sha"]:{a:[] for a in ARMS} for r in rows}
    for rep,key,arm,elapsed in times:
        series=grouped[key][arm]
        assert len(series)==rep and elapsed>0
        series.append(elapsed/1000)
    assert all(len(s)==6 for groups in grouped.values() for s in groups.values())
    def outcomes(diff):
        return dict(wins=sum(x<0 for x in diff),ties=sum(x==0 for x in diff),
                    losses=sum(x>0 for x in diff),median=median(diff),p95=pct(diff,.95))
    def cohort(co):
        latency={a:[median(grouped[r["sha"]][a]) for r in co] for a in ARMS}
        visits={a:[r["stats"][a].get("tested",0) for r in co] for a in ARMS}
        count=Counter()
        for r in co:
            count.update(r["stats"]["min_pair"])
        return dict(n=len(co),
                    latency_us={a:dict(p50=median(v),p95=pct(v,.95),mean=sum(v)/len(v)) for a,v in latency.items()},
                    p95_per_rep_us={a:[pct([grouped[r["sha"]][a][rep] for r in co],.95) for rep in range(6)] for a in ARMS},
                    min_pair_minus_us={a:outcomes([x-y for x,y in zip(latency["min_pair"],latency[a])]) for a in ARMS[:2]},
                    total_visited={a:sum(v) for a,v in visits.items()},
                    min_pair_minus_visits={a:outcomes([x-y for x,y in zip(visits["min_pair"],visits[a])]) for a in ARMS[:2]},
                    min_pair_counters=dict(count))
    cohorts={"all":rows,"after_shortcuts":[r for r in rows if not r["shortcut"]]}
    for r in rows:
        cohorts.setdefault(r["gband"],[]).append(r)
    pairs=[]
    for r in rows:
        vals={a:median(grouped[r["sha"]][a]) for a in ARMS}
        pairs.append(dict(sha=r["sha"],median_us=vals,min_pair_minus_directed_us=vals["min_pair"]-vals["directed"]))
    return dict(panels={k:cohort(v) for k,v in cohorts.items()},
                paired_by_query=pairs,distinct_tasks=len({r["task"] for r in rows}),
                oracle_worlds=sum(2**r["groups"] for r in rows),roster_sha256=ROSTER)


def run(panel):
    outputs = [HERE/name for name in ("correctness.json.gz","times.json.gz","results.json")]
    assert not any(path.exists() for path in outputs),"Preserve the original timing block"
    proc = psutil.Process()
    allowed = proc.cpu_affinity()
    proc.cpu_affinity([allowed[-1]])
    try:
        checks = warm(panel)
        methods = {r["sha"]:r["masks"] for r in checks}
        rng = random.Random(750429)
        cycles = {}
        for w in panel:
            cycle = list(ARMS)
            rng.shuffle(cycle)
            cycles[w["sha"]] = cycle
        measurements=[]
        load0 = psutil.cpu_percent(interval=.15)
        was_gc=gc.isenabled()
        gc.disable()
        try:
            for rep in range(6):
                order=panel.copy()
                rng.shuffle(order)
                for w in order:
                    inputs=seq(w)
                    key=w["sha"]
                    cycle=cycles[key]
                    shift=rep%len(cycle)
                    for arm in cycle[shift:]+cycle[:shift]:
                        start=time.perf_counter_ns()
                        ans=query(*inputs,arm)
                        elapsed=time.perf_counter_ns()-start
                        assert ans==methods[key][arm]
                        measurements.append([rep,key,arm,elapsed])
        finally:
            if was_gc: gc.enable()
        load1 = psutil.cpu_percent(interval=.15)
        meta = dict(python=sys.version,os=platform.platform(),cpu=platform.processor(),affinity=proc.cpu_affinity(),
                    allowed=allowed,system_load=[load0,load1],seed=750429,gc_disabled=True,
                    timer=time.get_clock_info("perf_counter").implementation,
                    resolution_ns=time.get_clock_info("perf_counter").resolution*1e9,
                    source_sha256={str(path.relative_to(HERE.parent)):digest(path.read_bytes()) for path in
                                   [COLD/"plans.py",COLD/"bench.py",COLD/"panel75.py",HERE/"PROTOCOL_RU.md",HERE/"search.py",HERE/"measure.py"]})
    finally:
        proc.cpu_affinity(allowed)
    save(outputs[0],checks)
    save(outputs[1],dict(metadata=meta,times=measurements))
    result=summary(checks,measurements)
    save(outputs[2],result)
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    panel=load_panel()
    if args.verify:
        checks=warm(panel)
        assert checks==load(HERE/"correctness.json.gz")
        raw=load(HERE/"times.json.gz")
        for name,expected in raw["metadata"]["source_sha256"].items():
            assert digest((HERE.parent/name).read_bytes())==expected
        result=summary(checks,raw["times"])
        assert result==load(HERE/"results.json")
    else:
        result=run(panel)
    print(result["panels"]["all"]["latency_us"],result["panels"]["all"]["total_visited"])
