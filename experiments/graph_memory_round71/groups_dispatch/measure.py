"""End-to-end in-memory latency for a fixed choice among two exact endpoint operators."""
import argparse
import gc
import gzip
import itertools
import json
import math
import os
import platform
import statistics
import sys
import time
from collections import Counter
from hashlib import sha256
from pathlib import Path

HERE=Path(__file__).resolve().parent
EXTERNAL=HERE.parent/"groups_external"
sys.path.insert(0,str(EXTERNAL))
from core import SOURCES, enumerate_groups, extrema, ranks, read, signature, windows

MODES=("enumeration","witnesses","dispatch")
PERMUTATIONS=list(itertools.permutations(MODES))
PROVENANCE=("PROTOCOL_RU.md","measure.py","../groups_external/core.py","../groups/group_rank.py",
            "../../graph_memory_round70/pinned/rank.py","../groups_external/times.json.gz",
            "../next_read_external/episodes.json.gz","../next_read_replication/episodes.json.gz",
            "../groups_external/windows-3.json.gz","../groups_external/windows-4.json.gz")


def digest(s):
    return sha256(s.encode() if isinstance(s,str) else s).hexdigest()


def write(name,obj,verify=False):
    path=HERE/name
    buf=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        old=path.read_bytes()
        assert buf==(gzip.decompress(old) if path.suffix==".gz" else old),name
    else:
        path.write_bytes(gzip.compress(buf,mtime=0) if path.suffix==".gz" else buf)


def key(w):
    return f"{w['run']}/{w['session']}/{w['stop']}"


def panel():
    # Project old receipts to window keys immediately. Individual elapsed times never enter this experiment.
    previous=read(EXTERNAL/"times.json.gz")
    old={f"{run}/{r['session']}/{r['stop']}" for run,rows in previous.items() for r in rows}
    assert len(old)==128
    source={run:list(windows(run)) for run in SOURCES}
    assert old=={key(w) for rows in source.values() for w in sorted(rows,key=signature)[:64]}
    all_windows={key(w):w for rows in source.values() for w in rows}
    excluded_projects={all_windows[k]["project"] for k in old}
    fresh={k:w for k,w in all_windows.items() if k not in old}
    catalog=[dict(key=k,run=w["run"],task=w["task"],project=w["project"],new_project=w["project"] not in excluded_projects,
                  free=len(w["blocks"])-1) for k,w in sorted(fresh.items())]
    assert Counter(w["run"] for w in fresh.values())=={"3":371,"4":387}
    return fresh,catalog


def enumeration(es,bs):
    return enumerate_groups(es,bs)[0]


def witnesses(es,bs):
    return extrema(es,bs,1<<(len(bs)-1))[0]


def dispatch(es,bs):
    if len(bs)-1<=4:
        return enumeration(es,bs)
    return witnesses(es,bs)


PLANS=dict(enumeration=enumeration,witnesses=witnesses,dispatch=dispatch)


def input_seal():
    _,catalog=panel()
    write("roster.json.gz",catalog)
    hashes={p:digest((HERE/p).read_bytes()) for p in (*PROVENANCE,"roster.json.gz")}
    write("input-seal.json",hashes)
    return hashes


def check_seal():
    assert all(digest((HERE/k).read_bytes())==h for k,h in read(HERE/"input-seal.json").items())


def check_witness(w,value,reference):
    es,bs=w["events"],w["blocks"];fixed=bs[-1]; orders={}
    assert set(value)=={int(p) for p in reference}
    for p,(lo,hi,absent,m1,m2) in value.items():
        ref=reference[str(p)]
        assert (lo,hi,int(absent))==tuple(ref[:3])
        for pos,m in ((lo,m1),(hi,m2)):
            assert m&fixed==fixed and all((m&g) in (0,g) for g in bs)
            if m not in orders:
                orders[m]={f:i for i,f in enumerate(ranks(es,m),1)}
            assert orders[m][p]==pos


def measure():
    check_seal()
    assert not (HERE/"times.json.gz").exists(),"Preserve frozen measurements."
    states,catalog=panel();assert read(HERE/"roster.json.gz")==catalog
    reference={}
    for run in SOURCES:
        reference.update({f"{run}/{w['session']}/{w['stop']}":w["files"] for w in read(EXTERNAL/f"windows-{run}.json.gz")})
    proc=None;affinity=None;chosen=None;error=None
    try:
        import psutil
        proc=psutil.Process()
        affinity=proc.cpu_affinity()
        if affinity:
            chosen=affinity[-1]
            proc.cpu_affinity([chosen])
            assert proc.cpu_affinity()==[chosen]
    except (ImportError,AttributeError,OSError) as exc:
        error=type(exc).__name__;chosen=None
    gc_before=gc.isenabled();checks=0
    warm={};samples={k:{m:[] for m in MODES} for k in states}
    all_orders={k:sorted(PERMUTATIONS,key=lambda perm:digest("R71/plan/"+k+"/"+",".join(perm))) for k in states}
    try:
        for k,w in states.items():
            es,bs=w["events"],w["blocks"]
            for name in all_orders[k][0]:
                v=PLANS[name](es,bs);check_witness(w,v,reference[k]);checks+=1
                warm[k,name]=v
        del reference
        gc.disable()
        for repeat in range(6):
            order=sorted(states,key=lambda k:digest("R71/window/"+k+"/"+str(repeat)))
            for k in order:
                es,bs=states[k]["events"],states[k]["blocks"]
                for name in all_orders[k][repeat]:
                    f=PLANS[name]
                    start=time.perf_counter_ns()
                    val=f(es,bs)
                    elapsed=time.perf_counter_ns()-start
                    assert val==warm[k,name]
                    checks+=1
                    samples[k][name].append(elapsed)
                    del val
    finally:
        if gc_before:gc.enable()
        if proc is not None and affinity and chosen is not None:proc.cpu_affinity(affinity)
    machine=dict(python=platform.python_version(),platform=platform.platform(),cpu=platform.processor(),ncpus=os.cpu_count(),
                 available_affinity=affinity,chosen_cpu=chosen,affinity_error=error,gc_disabled_during_times=True,
                 timer_resolution_s=time.get_clock_info("perf_counter").resolution,clock="perf_counter_ns",
                 warm_and_timed_witness_checks=checks)
    write("times.json.gz",samples)
    write("machine.json",machine)


def quantile(values,p):
    ordered=sorted(values)
    pos=(len(ordered)-1)*p
    a=math.floor(pos);b=math.ceil(pos)
    return (ordered[a]*(1-(pos-a))+ordered[b]*(pos-a))/1000


def summarize(rows,raw):
    if not rows:return None
    ids=[r["key"] for r in rows]
    med={m:[statistics.median(raw[k][m]) for k in ids] for m in MODES}
    q={m:dict(p50_us=quantile(med[m],.5),p95_us=quantile(med[m],.95),
              round_p95_us=[quantile([raw[k][m][i] for k in ids],.95) for i in range(6)]) for m in MODES}
    contrasts={}
    for m in ("enumeration","witnesses"):
        d=[statistics.median([a-b for a,b in zip(raw[k]["dispatch"],raw[k][m],strict=True)]) for k in ids]
        contrasts[m]=dict(dispatch_faster=sum(x<0 for x in d),tied=sum(x==0 for x in d),
            median_paired_delta_us=quantile(d,.5),p50_pct=(q["dispatch"]["p50_us"]/q[m]["p50_us"]-1)*100,
            p95_pct=(q["dispatch"]["p95_us"]/q[m]["p95_us"]-1)*100,
            rounds_lower_p95=sum(a<b for a,b in zip(q["dispatch"]["round_p95_us"],q[m]["round_p95_us"])))
    return dict(n=len(rows),tasks=len({r["task"] for r in rows}),projects=len({r["project"] for r in rows}),
                use_witnesses=sum(r["free"]>=5 for r in rows),plans=q,contrasts=contrasts)


def analyze(verify):
    check_seal()
    _,catalog=panel();assert catalog==read(HERE/"roster.json.gz")
    raw=read(HERE/"times.json.gz");assert set(raw)=={r["key"] for r in catalog}
    assert all(set(m)==set(MODES) and all(len(v)==6 and min(v)>0 for v in m.values()) for m in raw.values())
    masked={"all":catalog,"new_projects":[w for w in catalog if w["new_project"]]}
    for run in SOURCES:masked["run"+run]=[w for w in catalog if w["run"]==run]
    masked["free_le_4"]=[w for w in catalog if w["free"]<=4]
    masked["free_ge_5"]=[w for w in catalog if w["free"]>=5]
    result={name:summarize(rows,raw) for name,rows in masked.items()}
    write("results.json",result,verify)
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("phase",choices=["seal","measure","verify"])
    opts=cli.parse_args()
    if opts.phase=="seal": input_seal()
    if opts.phase=="measure":
        measure();summary=analyze(False)
        print(summary["all"])
    if opts.phase=="verify":
        print(analyze(True)["all"])
