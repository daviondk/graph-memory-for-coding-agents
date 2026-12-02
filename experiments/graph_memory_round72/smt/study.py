"""Benchmark one query with fresh state, separating common input work from model construction and search."""
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter_ns
import gc
import json
import platform
import random
import sys
import winreg
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from io72 import read,save
from methods import METHODS,common,endpoints,z3


def runonce(r,method,bounds):
    build,run=METHODS[method]
    clock=perf_counter_ns
    stats={}
    t0=clock()
    query=common(r["events"],r["fixed"],r["p"])
    known,mask=endpoints(query) if bounds else (False,None)
    t1=clock()
    if known:
        t2=t3=t1
    else:
        state=build(query)
        t2=clock()
        mask=run(query,state,stats)
        t3=clock()
        if method=="z3":
            solver_stats=state[0].statistics()
            stats["z3_counters"]={k:solver_stats.get_key_value(k) for k in solver_stats.keys() if "conflict" in k or "decision" in k}
    return dict(prep=t1-t0,build=t2-t1,search=t3-t2,total=t3-t0,bounds=bool(bounds),endpoint=known,witness=mask,
                sat=None if "unknown" in stats else mask is not None,stats=stats)


def quantile(values,p):
    vals=sorted(values)
    i=(len(vals)-1)*p
    lo=int(i)
    return vals[lo]+(i-lo)*(vals[min(lo+1,len(vals)-1)]-vals[lo])


def summarize(records,roster):
    panels={}
    for mode in ("bound","direct"):
        for subset in ("all","unresolved_endpoints"):
            for method in METHODS:
                rs=[v for v in records if v["mode"]==mode and v["method"]==method]
                if subset=="unresolved_endpoints":
                    rs=[v for v in rs if not roster[v["key"]]["endpoint"]]
                if not rs:
                    continue
                groups=defaultdict(list)
                for v in rs:
                    groups[v["key"]].append(v)
                summary=dict(queries=len(groups))
                for phase in ("prep","build","search","total"):
                    vals=[median(r[phase] for r in repeats)/1000 for repeats in groups.values()]
                    summary[phase+"_us"]=[median(vals),quantile(vals,.95)]
                panels["/".join((mode,subset,method))]=summary
    return panels


def main():
    roster=read(HERE/"roster.json.gz")
    assert sha256((HERE/"roster.json.gz").read_bytes()).hexdigest()==read(HERE/"selection.json")["roster_sha256"]
    assert z3.get_version_string()=="4.15.4"
    small=dict(events=[(1,["r"]),(2,["p","s"])],p="p",fixed=2)
    for _ in range(3):
        for name in METHODS:
            assert runonce(small,name,False)["sat"]
    fields=["/".join((m,k)) for m in ("direct","bound") for k in METHODS]
    rng=random.Random(72083)
    timings=[]
    coverage={r["key"]:dict(cell=r["cell"]) for r in roster}
    schedule=[]
    # Fresh state in every variant; library code and the Python runtime are warm.
    for repeat in range(5):
        cases=list(roster)
        rng.shuffle(cases)
        for r in cases:
            variants=list(fields)
            rng.shuffle(variants)
            schedule.append([repeat,r["key"],variants])
            for tag in variants:
                mode,name=tag.split("/")
                row=runonce(r,name,mode=="bound")
                row.update(key=r["key"],repeat=repeat,method=name,mode=mode)
                timings.append(row)
                if mode=="bound":
                    coverage[r["key"]]["endpoint"]=row["endpoint"]
                if row["sat"] is not None:
                    assert coverage[r["key"]].setdefault("sat",row["sat"])==row["sat"]
    save(HERE/"raw-times.json.gz",timings)
    save(HERE/"schedule.json.gz",schedule)
    save(HERE/"results.json",dict(summary=summarize(timings,coverage),outcomes=coverage,units="microseconds, p50 then p95 over per-query medians"))
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        cpu=winreg.QueryValueEx(key,"ProcessorNameString")[0].strip()
    save(HERE/"environment.json",dict(cpu=cpu,platform=platform.platform(),python=platform.python_version(),z3=z3.get_version_string(),
         gc_enabled=gc.isenabled(),counts=dict(rows=len(timings),tasks=len(coverage)),source_hashes={p.name:sha256(p.read_bytes()).hexdigest()
         for p in (HERE/"methods.py",HERE/"study.py",HERE/"roster.json.gz",HERE/"library.json")}))
    for k,data in summarize(timings,coverage).items():
        print(k,data["queries"],data["total_us"])
    print("sat/endpoints",sum(c["sat"] for c in coverage.values()),sum(c["endpoint"] for c in coverage.values()))


if __name__=="__main__":
    main()
