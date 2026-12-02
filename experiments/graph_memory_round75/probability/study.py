"""Evaluate the frozen rank maps, preserving integer weights and per-query evidence."""
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
import statistics
import sys
import time
import tracemalloc

import evaluation as ev

HERE=Path(__file__).resolve().parent
ROSTER=HERE.parents[1]/"graph_memory_round73/probe/roster.json.gz"
EXPECTED="1f15795bf020d9f4a945cd0a357b5d7efeb12df5e1a821a6e0380f3727affb3f"
SCENARIOS=("forward","uniform","reverse")
ENGINES={"submask":ev.sparse,"zeta":ev.zeta}
SEED=75031

def data():
    archive=ROSTER.read_bytes()
    assert sha256(archive).hexdigest()==EXPECTED
    return json.loads(gzip.decompress(archive))["rows"]

def store(name,obj,verify):
    f=HERE/name
    canonical=json.loads(json.dumps(obj))
    if verify:
        blob=f.read_bytes()
        assert json.loads(gzip.decompress(blob) if name.endswith(".gz") else blob)==canonical,name
        return
    if name.endswith(".gz"):
        blob=json.dumps(canonical,sort_keys=True,separators=(",",":")).encode()
        f.write_bytes(gzip.compress(blob,mtime=0))
    else:
        f.write_text(json.dumps(canonical,sort_keys=True,indent=2)+"\n",encoding="utf-8")

def load(name):
    with gzip.open(HERE/name,"rt",encoding="utf-8") as fh:return json.load(fh)

def exact():
    answers=[]
    for row in data():
        for variant in SCENARIOS:
            g=row["g"]; truth=int(row["truth"],16)
            nums,d=ev.profile(g,variant)
            a=ev.sparse(truth,nums,d)
            b=ev.zeta(truth,nums,d)
            assert a==b
            answer=ev.solve(truth,nums,d,a)
            answers.append(dict(key=row["key"],task=row["task"],g=g,scenario=variant,answer=answer))
    return answers

def mean(vals):
    return float(sum(vals)/len(vals))

def describe(rows):
    out={}
    for variant in SCENARIOS:
        part=[r for r in rows if r["scenario"]==variant]
        risks=defaultdict(list)
        certs=defaultdict(list)
        bytask=defaultdict(list)
        gaps=[]
        pins=Counter()
        pin95=[]
        pin100=[]
        near=[]
        for r in part:
            a=r["answer"]; n=a["total"]
            entries={k:(p[0],p[1]) for k,p in a["plans"].items()}
            entries["one"]=(a["one"][0],a["one"][2])
            entries["none"]=a["none"]
            for method,(risk,cert) in entries.items():
                risks[method].append(Fraction(risk,n))
                certs[method].append(Fraction(cert,n))
            gap=risks["fixed"][-1]-risks["adaptive"][-1]
            assert gap>=0
            bytask[r["task"]].append(gap)
            gaps.append((gap,r["key"]))
            k95,k100=(m.bit_count() for m in a["pins"])
            assert k95<=k100
            pin95.append(k95);pin100.append(k100)
            pins[str(k100-k95)]+=1
            near.append(Fraction(a["yes"],n))
        ordered=sorted(gaps,reverse=True)
        out[variant]=dict(queries=len(part),tasks=len(bytask),
               mean_error={k:mean(v) for k,v in risks.items()},mean_certified={k:mean(v) for k,v in certs.items()},
               mean_rank2_probability=mean(near),adaptive_gain_query=mean([v for v,k in gaps]),
               adaptive_gain_equal_task=mean([sum(v)/len(v) for v in bytask.values()]),
               adaptive_wins=sum(v>0 for v,k in gaps),adaptive_ties=sum(v==0 for v,k in gaps),
               max_gain=float(ordered[0][0]),max_key=ordered[0][1],min_gain=float(ordered[-1][0]),min_key=ordered[-1][1],
               pins95_mean=mean(pin95),pins100_mean=mean(pin100),pins_saved_hist=dict(pins))
    return out

def timings():
    load_ns=[]
    for _ in range(5):
        t=time.perf_counter_ns(); roster=data(); load_ns.append(time.perf_counter_ns()-t)
    rng=random.Random(SEED);raw=[]
    for phase in range(5):
        jobs=[(i,k) for i in range(len(roster)) for k in ENGINES]
        rng.shuffle(jobs)
        for i,k in jobs:
            row=roster[i];truth=int(row["truth"],16);num,d=ev.profile(row["g"],"forward")
            begin=time.perf_counter_ns()
            table=ENGINES[k](truth,num,d)
            after=time.perf_counter_ns()
            answer=ev.solve(truth,num,d,table)
            end=time.perf_counter_ns()
            raw.append([phase,row["key"],k,after-begin,end-after,end-begin])
    peaks=[]
    for row in roster:
        t=int(row["truth"],16); num,d=ev.profile(row["g"],"forward")
        for k,engine in ENGINES.items():
            tracemalloc.start()
            ret=ev.solve(t,num,d,engine(t,num,d))
            _,peak=tracemalloc.get_traced_memory()
            tracemalloc.stop()
            peaks.append([row["key"],k,peak])
    return dict(seed=SEED,environment={"python":sys.version,"cpu":platform.processor(),"system":platform.platform()},
                archive_ns=load_ns, columns=["round","query","algorithm","index_ns","warm_query_ns","total_ns"],rows=raw,
                peak_columns=["query","algorithm","peak_bytes"],peaks=peaks)

def percentile(vals,p):
    vals=sorted(vals); ix=(len(vals)-1)*p; k=int(ix)
    return vals[k]+(vals[min(k+1,len(vals)-1)]-vals[k])*(ix-k)

def perf(a):
    rows=a["rows"]
    assert len(rows)==len(data())*2*5
    out={}
    for name in ENGINES:
        ets=[r for r in rows if r[2]==name]
        summary={}
        for i,stage in ((3,"index_us"),(4,"warm_us"),(5,"total_us")):
            bykey=defaultdict(list)
            for row in ets:
                assert row[3]+row[4]==row[5]
                bykey[row[1]].append(row[i]/1e3)
            assert all(len(t)==5 for t in bykey.values())
            vals=[statistics.median(v) for v in bykey.values()]
            summary[stage]=dict(p50=percentile(vals,.5),p95=percentile(vals,.95))
        memory=[r[2] for r in a["peaks"] if r[1]==name]
        summary["peak_tracemalloc_bytes"]=dict(p50=percentile(memory,.5),p95=percentile(memory,.95),max=max(memory))
        out[name]=summary
    return out

if __name__=="__main__":
    verify="--verify" in sys.argv
    rows=exact()
    store("answers.json.gz",rows,verify)
    store("summary.json",describe(rows),verify)
    timing=load("measurements.json.gz") if verify else timings()
    store("measurements.json.gz",timing,verify)
    store("performance.json",perf(timing),verify)
    print(json.dumps(describe(rows)["forward"]))
