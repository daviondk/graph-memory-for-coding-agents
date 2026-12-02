"""Frozen cold search plans on a matched per-family landmark panel."""
import argparse
from collections import Counter
from fractions import Fraction
import gc
import platform
import random
from statistics import median
import sys
import time

import psutil
from panel_transfer import HERE,EXP,digest,load,save
RCOLD=HERE.parent/"rivals_cold"
sys.path.insert(0,str(RCOLD))
from search import query
from panel import windows as claude_windows
ARMS=("cardinality","directed","min_pair")
def verify_overlap(rows):
    # Independent membership check from causal R73 source windows without ranking them.
    claude={r["task"] for r in claude_windows()};assert len(claude)==108
    for r in rows:assert r["issue_overlap_Claude"]==(digest("swe-rebench-r71/task/"+r["task"])[:20] in claude)
def literal(events,source,p):
    sums={};latest={}
    for i,(width,row) in enumerate(events):
        if source&(1<<i):
            for j,f in enumerate(row):
                sums[f]=sums.get(f,0)+Fraction(1,width);latest[f]=(i,-j)
    order=sorted(sums,key=lambda v:(sums[v],latest[v]),reverse=True)
    return order.index(p)+1 if p in sums else None
def check(w):
    e,f,g,p=(w[k] for k in ("events","fixed","groups","target"))
    states=[f]
    for group in g:states += [s|group for s in states]
    full=(1<<len(g))-1;winners={};initial=None
    for kept,s in enumerate(states):
        rank=literal(e,s,p)
        if kept==full:initial=rank
        if rank==2:winners[full^kept]=(full^kept).bit_count()
    minimum=min(winners.values()) if winners else None
    d={};stats={}
    for arm in ARMS:
        cnt=Counter();witness=query(e,f,g,p,arm,cnt)
        assert (witness is None and not winners) or (witness in winners and winners[witness]==minimum)
        d[arm]=witness;stats[arm]=dict(cnt)
    assert w["target"] in {v for _,row in e for v in row}
    return dict(key=w["key"],task=w["task"],repo=w["repo"],family=w["family"],H=w["H"],target=p,
                initial_rank=initial,minimum=minimum,oracle_worlds=len(states),masks=d,stats=stats)
def pct(v,q):
    order=sorted(v);n=(len(order)-1)*q;k=int(n)
    return order[k]+(n-k)*(order[min(k+1,len(order)-1)]-order[k])
def profile(rows,times):
    data={w["key"]:{m:[] for m in ARMS} for w in rows}
    for _,key,method,n in times:
        if key in data:data[key][method].append(n/1000)
    assert all(len(v)==6 for cases in data.values() for v in cases.values())
    query_med={k:{m:median(ls) for m,ls in v.items()} for k,v in data.items()}
    def tally(sub):
        out={}
        for m in ARMS:
            v=[query_med[x["key"]][m] for x in sub]
            out[m]=dict(p50_us=median(v),p95_us=pct(v,.95),mean_us=sum(v)/len(v),tested=sum(w["stats"][m].get("tested",0) for w in sub))
        return out
    def shortcut(row):
        s=row["stats"]["min_pair"];return "already_second" in s or "elementary_impossible" in s
    out=tally(rows);issues=sorted({r["task"] for r in rows});loo={}
    for i in issues:
        left=tally([w for w in rows if w["task"]!=i])
        loo[i]={m:left["min_pair"]["p95_us"]-left[m]["p95_us"] for m in ("directed","cardinality")}
    sensitivity={}
    sign=lambda x: (x>0)-(x<0)
    for m in ("directed","cardinality"):
        delta=out["min_pair"]["p95_us"]-out[m]["p95_us"];vs=[v[m] for v in loo.values()]
        sensitivity[m]=dict(delta_p95_us=delta,leave_one_min_us=min(vs),leave_one_max_us=max(vs),
                            reversals=sum(sign(x)!=sign(delta) for x in vs),
                            wins=sum(query_med[w["key"]]["min_pair"]<query_med[w["key"]][m] for w in rows))
    unresolved=[w for w in rows if not shortcut(w)]
    return dict(n=len(rows),tasks=len(issues),repos=len({w["repo"] for w in rows}),timing=out,leave_one_out=loo,
        sensitivity=sensitivity,oracle_worlds=sum(w["oracle_worlds"] for w in rows),
        distances=dict(Counter(str(w["minimum"]) for w in rows)),shared_quick_checks=sum(map(shortcut,rows)),
        min_pair_pair_checks=sum(w["stats"]["min_pair"].get("pairs_checked",0) for w in rows),
        not_resolved_by_quick_checks=dict(n=len(unresolved),timing=tally(unresolved) if unresolved else {}))
def analyze(checks,raw):
    return dict(by_family={fam:profile([r for r in checks if r["family"]==fam],raw["times"]) for fam in ("moatless","codestory")},
                roster_sha=digest((HERE/"roster.json.gz").read_bytes()),timing_sha=digest((HERE/"times.json.gz").read_bytes()),
                correctness_sha=digest((HERE/"correctness.json.gz").read_bytes()))
def run(verify):
    rows=load(HERE/"roster.json.gz");verify_overlap(rows)
    if verify:
        checks=[check(w) for w in rows];save("correctness.json.gz",checks,True)
        save("results.json",analyze(checks,load(HERE/"times.json.gz")),True);print("Verified",len(checks));return
    assert not (HERE/"times.json.gz").exists()
    proc=psutil.Process();allowed=proc.cpu_affinity();proc.cpu_affinity([allowed[-1]])
    raw=[];rng=random.Random(750517);rng_orders={}
    try:
        # The independent oracle and instrumented one-pass warmup are outside timing.
        checks=[check(w) for w in rows];truth={v["key"]:v["masks"] for v in checks}
        for w in rows:
            a=list(ARMS);rng.shuffle(a);rng_orders[w["key"]]=a
        stats0=psutil.cpu_percent(interval=.15)
        was_gc=gc.isenabled();gc.disable()
        try:
            for rep in range(6):
                ordered=rows.copy();rng.shuffle(ordered)
                for w in ordered:
                    e,f,g,p=(w[k] for k in ("events","fixed","groups","target"))
                    k=w["key"];a=rng_orders[k];off=rep%3
                    for m in a[off:]+a[:off]:
                        before=time.perf_counter_ns()
                        result=query(e,f,g,p,m)
                        elapsed=time.perf_counter_ns()-before
                        assert result==truth[k][m]
                        raw.append([rep,k,m,elapsed])
        finally:
            if was_gc:gc.enable()
        stats1=psutil.cpu_percent(interval=.15)
        output=dict(times=raw,metadata=dict(python=sys.version,os=platform.platform(),cpu=platform.processor(),allowed=allowed,
                affinity=proc.cpu_affinity(),system_cpu_percent_snapshots=[stats0,stats1],timer=time.get_clock_info("perf_counter").implementation,
                resolution_ns=time.get_clock_info("perf_counter").resolution*1e9,gc_disabled_while_timing=True,seed=750517,
                implementation_sha={label:digest(path.read_bytes()) for label,path in
                   [("search.py",RCOLD/"search.py"),("plans.py",HERE.parent/"cold/plans.py"),("transfer_study.py",HERE/"transfer_study.py")]}))
        save("correctness.json.gz",checks);save("times.json.gz",output)
        summary=analyze(checks,output);save("results.json",summary)
        for fam,v in summary["by_family"].items():
            print(fam,v["n"],v["timing"],v["sensitivity"],v["distances"],v["shared_quick_checks"],v["oracle_worlds"])
    finally:proc.cpu_affinity(allowed)
if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--verify",action="store_true");args=cli.parse_args();run(args.verify)
