"""Replay statistics from the archived timing receipt; no new timings in this step."""
from collections import defaultdict
from math import ceil
import random
from statistics import median
import sys
from roster import HERE,h,read,write

def nearest(values,p):return sorted(values)[ceil(len(values)*p)-1]

def main(verify):
    record=read("measurements.json.gz");panel=read("roster.json")["panel"]
    n=len(panel);blocks=defaultdict(list);by_run=defaultdict(list)
    for r in panel:by_run[r["run"]].append(r["key"])
    for rep,key,kind,p,ns in record["ns"]:blocks[key,kind,p].append(ns/1000)
    assert len(record["ns"])==n*7*5*4 and all(len(v)==7 for v in blocks.values())
    meds={k:median(v) for k,v in blocks.items()};kinds=("fetch","top_db","top_hot","second_db","second_hot");plans=tuple(record["files"])
    qs=[r["key"] for r in panel]
    rng=random.Random(72042);draws=[[k for group in by_run.values() for k in rng.choices(group,k=len(group))] for _ in range(10000)]
    result=dict(records=308,panel=n,timing_count=len(record["ns"]),worlds=sum(2**(r["n"]-1) for r in panel),systems={},contrasts={},amortized={})
    for p in plans:
        sysrec=result["systems"][p]=dict(record["files"][p],build_ms=median(record["build_ns"][p])/1e6)
        for t in kinds:
            values=[meds[k,t,p] for k in qs]
            sysrec[t]={"p50_us":nearest(values,.50),"p95_us":nearest(values,.95)}
    for t in kinds:
        for p in ("varint_raw","varint_exact","ordered_raw"):
            ds={k:meds[k,t,"ordered_exact"]-meds[k,t,p] for k in qs}
            drawsums=sorted(median(ds[k] for k in sample) for sample in draws)
            result["contrasts"][t+"_vs_"+p]=dict(median_delta_us=median(ds.values()),ci95=[drawsums[249],drawsums[9749]],
                     wins=sum(d<0 for d in ds.values()),ties=sum(d==0 for d in ds.values()))
    for t in ("top_hot","second_hot"):
        estimates={p:[meds[k,"fetch",p]+5*meds[k,t,p] for k in qs] for p in plans}
        curves={p:dict(p50_us=nearest(x,.50),p95_us=nearest(x,.95)) for p,x in estimates.items()}
        crossings={}
        for p in ("varint_raw","varint_exact"):
            # Per-session model D_a + n Q_a versus D_b + n Q_b; only genuine positive crossover included.
            vals=[];initially_more=0;initially_less=0
            for k in qs:
                d=meds[k,"fetch","ordered_exact"]-meds[k,"fetch",p]
                slope=meds[k,t,"ordered_exact"]-meds[k,t,p]
                if slope and -d/slope>0:
                    vals.append(-d/slope);initially_more+=d>0;initially_less+=d<0
            crossings[p]=dict(n=len(vals),median_queries=median(vals) if vals else None,initially_more=initially_more,initially_less=initially_less)
        result["amortized"][t]=dict(five_requests=curves,positive_crossovers=crossings)
    if verify:assert result==read("results.json")
    else:write("results.json",result)
    for p,row in result["systems"].items():print(p,round(row["build_ms"],2),[(k,round(row[k]["p50_us"],2),round(row[k]["p95_us"],2)) for k in kinds])
    print("Paired",result["contrasts"]["second_db_vs_varint_raw"],result["contrasts"]["second_db_vs_varint_exact"],"worlds",result["worlds"])
    print(result["amortized"])


if __name__=="__main__":main("--verify" in sys.argv)
