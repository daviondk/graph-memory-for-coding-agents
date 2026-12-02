"""Warm query timings, with all controls sharing exact integer similarity ranks."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
from statistics import median
import sys
from time import perf_counter_ns
from operators import SnapshotIndex, raw
from project import HERE, read, save


def measure():
    scenes = read(HERE/"snapshots.json.gz")
    panels = {s["id"]: s for s in scenes}
    indexes, lookup, builds = {},{},{}
    for scene in scenes:
        iid=scene["id"]
        start=perf_counter_ns()
        idx=SnapshotIndex(scene)
        built=perf_counter_ns()
        table={n:idx.affected(n) for n in idx.edits}
        end=perf_counter_ns()
        lookup[iid],indexes[iid]=table,idx
        builds[iid]=[built-start,end-built,len(table)]
    cases = sorted([(s["id"],n) for s in scenes for n,_,_ in s["events"]],
                   key=lambda a:sha256((a[0]+"|"+str(a[1])).encode()).digest())[:192]
    rng=random.Random(75051)
    modes=("replay","scan","affected","lookup")
    rows=[]
    for iid,n in cases:
        scene,idx,table=panels[iid],indexes[iid],lookup[iid]
        methods=(lambda:raw(scene,n),lambda:idx.scan(n),lambda:idx.affected(n),lambda:table[n])
        for method in methods:
            assert method()==table[n]
        trials={m:[] for m in modes}
        for rep in range(9):
            order=list(range(4));rng.shuffle(order)
            for j in order:
                fn=methods[j]
                start=perf_counter_ns()
                for _ in range(8):
                    fn()
                trials[modes[j]].append((perf_counter_ns()-start)/8)
        rows.append({"id":iid,"source":n,"paths":idx.n,"changed":len(idx.edits[n]),"times_ns":trials})
    return {"build_ns":builds,"cases":rows,"python":sys.version.split()[0],"platform":platform.platform()}


def percentile(data,p):
    x=sorted(data)
    j=(len(x)-1)*p
    i=int(j)
    return x[i]+(j-i)*(x[min(i+1,len(x)-1)]-x[i])


def summarize(data):
    cases=data["cases"]
    assert len(cases)==len({(r["id"],r["source"]) for r in cases})==192
    out={}
    for name,predicate in [("all",lambda r:True),("up_to_16_paths",lambda r:r["paths"]<=16),
                           ("17_plus_paths",lambda r:r["paths"]>16)]:
        rows=[r for r in cases if predicate(r)]
        if not rows:
            continue
        def unit(r,m):
            return median(r["times_ns"][m])/1000
        out[name]={"n":len(rows),"by_mode_us":{m:[round(percentile([unit(r,m) for r in rows],p),3)
                        for p in (.5,.95)] for m in ("replay","scan","affected","lookup")},
                   "local_faster_than_scan":sum(unit(r,"affected")<unit(r,"scan") for r in rows)}
    out["build_ms"]={name:round(sum(r[i] for r in data["build_ns"].values())/1e6,3)
                     for i,name in enumerate(("all_indexes","additional_materialization"))}
    return out


if __name__=="__main__":
    verify="--verify" in sys.argv
    path=HERE/"timings.json.gz"
    if not verify:
        save(path,measure(),False)
    stats=summarize(read(path))
    data=(json.dumps(stats,indent=2,sort_keys=True)+"\n").encode()
    report=HERE/"timing-summary.json"
    if verify: assert data==report.read_bytes()
    else: report.write_bytes(data)
    print(stats)
