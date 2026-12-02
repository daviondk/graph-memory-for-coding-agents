"""Paired warm query timings and exhaustive boundary audit against frozen answers."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
from statistics import median
import sys
from time import perf_counter_ns

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from operators import SnapshotIndex,blend
from fast import Guard

def readpath(path):
    return json.loads(gzip.decompress(path.read_bytes()))

def percentile(xs,q):
    x=sorted(xs); pos=(len(x)-1)*q; a=int(pos)
    return x[a]+(pos-a)*(x[min(a+1,len(x)-1)]-x[a])

def pair():
    snapshots=readpath(HERE.parent/"snapshots.json.gz")
    pred={x["id"]:x for x in readpath(HERE.parent/"predictions.json.gz")["rows"]}
    timings=readpath(HERE.parent/"timings.json.gz")
    indexed={}
    counts=Counter()
    builds=[]
    ops=[]
    for s in snapshots:
        t=perf_counter_ns()
        idx=SnapshotIndex(s);u=perf_counter_ns();guard=Guard(idx,blend);v=perf_counter_ns()
        builds.append([s["id"],u-t,v-u])
        indexed[s["id"]]=(idx,guard)
        for n,actual,_ in pred[s["id"]]["worlds"]:
            expected=tuple(tuple(v) for v in actual)
            actual,flags,refresh=guard.answer(n,True)
            assert actual==idx.affected(n)==expected
            assert flags==[guard.views[i]==actual[i] for i in range(2)]
            counts["queries"]+=1
            counts[f"{sum(flags)}_skipped"]+=1
            counts["sorts_skipped"]+=sum(flags)
            counts["guard_key_evaluations"]+=refresh
            counts["affected_key_evaluations"]+=len(idx.edits[n])
            ops.append([s["id"],n,int(flags[0]),int(flags[1]),refresh,len(idx.edits[n])])
    designated=[(r["id"],r["source"]) for r in timings["cases"]]
    allcases=[(s["id"],n) for s in snapshots for n,_,_ in s["events"]]
    check=sorted(allcases,key=lambda a:sha256(f"{a[0]}|{a[1]}".encode()).digest())[:192]
    assert designated==check
    rng=random.Random(75059); records=[]
    for iid,n in check:
        idx,guard=indexed[iid]
        methods=(idx.affected,guard.answer)
        one=[[],[]]
        for _ in range(9):
            order=[0,1];rng.shuffle(order)
            for i in order:
                fn=methods[i]
                start=perf_counter_ns()
                for repeat in range(8):
                    fn(n)
                one[i].append(perf_counter_ns()-start)
        records.append([iid,n,idx.n,*one])
    return dict(raw=records,builds=builds,ops=ops,counts=dict(counts),metadata=dict(seed=75059,python=sys.version,platform=platform.platform()))

def summarize(data):
    out={}
    for name,predicate in (("all",lambda n:True),("small",lambda n:n<=16),("large",lambda n:n>16)):
        rows=[r for r in data["raw"] if predicate(r[2])]
        summary={}
        for i,label in ((3,"affected"),(4,"guard")):
            vals=[median(r[i])/8000 for r in rows]  # 8 calls per total, ns to microseconds
            summary[label]=[round(percentile(vals,q),3) for q in (.5,.95)]
        summary["queries"]=len(rows)
        summary["guard_faster"]=sum(median(r[4])<median(r[3]) for r in rows)
        out[name]=summary
    return dict(times_us=out,counts=data["counts"],build_ms=[sum(row[i] for row in data["builds"])/1e6 for i in (1,2)])

def verify(data):
    snapshots=readpath(HERE.parent/"snapshots.json.gz")
    preds={r["id"]:r for r in readpath(HERE.parent/"predictions.json.gz")["rows"]}
    checked=[]
    for s in snapshots:
        idx=SnapshotIndex(s);guard=Guard(idx,blend)
        for n,views,_ in preds[s["id"]]["worlds"]:
            result,flags,keys=guard.answer(n,True)
            assert list(map(list,result))==views
            assert flags==[result[i]==guard.views[i] for i in range(2)]
            checked.append([s["id"],n,int(flags[0]),int(flags[1]),keys,len(idx.edits[n])])
    assert checked==data["ops"]
    assert len(data["raw"])==192 and all(len(r[3])==len(r[4])==9 for r in data["raw"])
    assert data["counts"]["sorts_skipped"]==sum(r[2]+r[3] for r in checked)
    assert data["counts"]["guard_key_evaluations"]==sum(r[4] for r in checked)

if __name__=="__main__":
    raw=HERE/"raw.json.gz";out=HERE/"results.json"
    if "--verify" in sys.argv:
        data=readpath(raw)
        verify(data)
        assert summarize(data)==json.loads(out.read_bytes())
    else:
        data=pair();verify(data)
        raw.write_bytes(gzip.compress(json.dumps(data,sort_keys=True,separators=(",",":")).encode(),mtime=0))
        out.write_text(json.dumps(summarize(data),sort_keys=True,indent=2)+"\n",encoding="utf-8")
    print(summarize(data))
