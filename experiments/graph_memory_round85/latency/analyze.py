"""Audit raw timing blocks and recompute summaries from these files alone, without clock access."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import numpy as np

from schedule import NAMES, ORDERS, SEED, schedule

HERE=Path(__file__).resolve().parent
PAIRS=(("PlusByte","UniformParts"),("PlusByte","Fused"),("UniformParts","Fused"))


def load(path):
    data=path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def unpack(catalog,raw):
    sizes=defaultdict(Counter)
    stream=defaultdict(list)
    for planned,got in zip(schedule(catalog),raw,strict=True):
        rep,key,phase,order=planned
        assert list(planned)==got[:4]
        payload=got[4]
        assert len(payload)==len(NAMES)
        sizes[(key,phase)][order]+=1
        values={}
        for name,val in zip(ORDERS[order],payload,strict=True):
            if phase=="stream":
                assert type(val) is int and val>0
                values[name]=val
            else:
                assert isinstance(val,list) and len(val)==catalog[key]["reads"]
                assert all(type(v) is int and v>0 for v in val)
                values[name]=val
        stream[(key,phase)].append(values)
    for (key,phase),freq in sizes.items():
        assert sorted(freq.values())==([1]*6 if phase=="hot" else [2]*6)
    return stream


def statistics(keys, rates, catalog):
    projects=sorted({catalog[k]["project"] for k in keys})
    ids=np.array([projects.index(catalog[k]["project"]) for k in keys])
    draws=np.random.default_rng(SEED).integers(len(projects),size=(10000,len(projects)))
    den=np.bincount(ids)[draws].sum(axis=1)
    per={name:np.array([rates[k][name] for k in keys]) for name in NAMES}
    absolute={m:float(np.median(v,axis=1).mean()) for m,v in per.items()}
    contrast={}
    for a,b in PAIRS:
        effects=np.median(per[a]-per[b],axis=1)
        sims=np.bincount(ids,weights=effects)[draws].sum(axis=1)/den
        contrast[a+"-"+b]=dict(mean=float(effects.mean()),ci95=np.quantile(sims,[.025,.975]).tolist(),
                                lower=int(sum(effects<0)),tie=int(sum(effects==0)),higher=int(sum(effects>0)))
    return dict(tasks=len(keys),projects=len(projects),absolute=absolute,contrast=contrast)


def records(catalog,stream):
    panels={}
    for panel in sorted({v["panel"] for v in catalog.values()}):
        allkeys=sorted(k for k,v in catalog.items() if v["panel"]==panel)
        active=[k for k in allkeys if catalog[k]["reads"]]
        plans={}
        pooled={}
        for phase in ("query","stream","hot"):
            if (allkeys[0],phase) not in stream:
                continue
            if phase=="stream":
                costs={k:{m:np.array([r[m] for r in stream[(k,phase)]])/1e6 for m in NAMES} for k in allkeys}
                plans["stream_ms_per_session"]=statistics(allkeys,costs,catalog)
                scaled={k:{m:v*1e3/catalog[k]["reads"] for m,v in costs[k].items()} for k in active}
                plans["stream_us_per_read"]=statistics(active,scaled,catalog)
                continue
            div=1e3*(8 if phase=="hot" else 1)
            rates={}
            medians=defaultdict(list)
            for k in active:
                rates[k]={}
                for m in NAMES:
                    arr=np.array([r[m] for r in stream[(k,phase)]],dtype=float)/div
                    assert arr.shape[1]==catalog[k]["reads"]
                    rates[k][m]=arr.mean(axis=1)
                    medians[m].extend(np.median(arr,axis=0))
            plans[phase+"_us_per_read"]=statistics(active,rates,catalog)
            pooled[phase+"_us"]={m:np.quantile(v,[.5,.95]).tolist() for m,v in medians.items()}
        totals={m:dict(sum((Counter(catalog[k]["counts"][m]) for k in allkeys),Counter())) for m in NAMES}
        panels[panel]=dict(sessions=len(allkeys),reads=sum(catalog[k]["reads"] for k in allkeys),
                           sources=sum(catalog[k]["sources"] for k in allkeys),methods=totals,
                           time=plans,pooled_median_p95=pooled)
    return panels


def compute(folder):
    catalog=load(folder/"catalog.json.gz")
    raw=load(folder/"measurements.json.gz")
    stream=unpack(catalog,raw)
    return records(catalog,stream)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,default=HERE)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    res=compute(args.out)
    path=args.out/"results.json"
    if args.verify:
        assert res==load(path)
    else:
        with path.open("x",encoding="utf-8") as f:
            json.dump(res,f,ensure_ascii=True,sort_keys=True,separators=(",",":"))
            f.write("\n")
    print("Cursor3 Query in us/Read:",res["Cursor3"]["time"]["query_us_per_read"]["contrast"]["PlusByte-UniformParts"])

