"""Audit the untouched Git inputs, route choices, SQL receipts and paired timing panel."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import random

import experiment as job

ARMS=("id","paths","stream","mixed")


def quantiles(xs):
    a=sorted(xs)
    def val(p):
        loc=(len(a)-1)*p
        i=int(loc)
        return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(loc-i)
    return dict(median=val(.5),q1=val(.25),q3=val(.75),min=a[0],max=a[-1])


def recent(past):
    seen=Counter()
    out=defaultdict(Counter)
    for _,count,names in past:
        if not 2<=count<=20: continue
        assert len(names)==len(set(names))==count
        for anchor in names:
            if seen[anchor]<8:
                out[anchor].update(n for n in names if n!=anchor)
                seen[anchor]+=1
    return out


def expected_query(record,old,graph,order):
    a,c,previous=old
    basket=set(c)
    merged=Counter()
    neighbors=0
    for anchor in set(a):
        if anchor in graph:
            es=graph[anchor]
            merged.update({p:n for p,n in es.items() if p in basket})
            neighbors+=len(es)
    assert merged==Counter(previous) and (len(merged),sum(merged.values()))==(record["positive"],record["weight"])
    assert job.s.prior.fingerprint(dict(merged))==record["hash"]
    assert (len(a),len(c))==(record["anchor_count"],record["eligible"])
    if not (a and c): branch="empty"
    elif max(len(p.encode()) for p in a+c)>=480: branch="long_id"
    elif neighbors==0: branch="absent"
    elif neighbors>20: branch="degree_id"
    else: branch="stream"
    directed={"empty":(0,0),"long_id":(1,len(merged)),"absent":(1,1),
              "degree_id":(2,1+len(merged)),"stream":(2,1+neighbors)}
    active=int(bool(a and c))
    expected_counts={"id":(active,len(merged)),"paths":(active,len(merged)),"stream":(active,neighbors),
                     "mixed":directed[branch]}
    for m,(calls,n) in expected_counts.items():
        assert record["counter"][m]=={"calls":calls,"rows":n}
    assert record["route"]==branch
    assert [b["order"] for b in record["blocks"]]==order
    assert all(Counter(o[k] for o in order)=={m:2 for m in ARMS} for k in range(4))
    assert all(set(b["ns"])==set(ARMS) and all(type(n) is int and n>0 for n in b["ns"].values()) for b in record["blocks"])
    return branch


def audit(file):
    raw=job.s.prior.service.read(file)
    assert raw["blocks"]==8 and raw["inner"]==32 and raw["seed"]==650318
    sources=job.roster()
    rng=random.Random(raw["seed"])
    order=sorted(sources)
    rng.shuffle(order)
    assert [r["base"] for r in raw["records"]]==order
    panels=defaultdict(list)
    stores=defaultdict(lambda:{a:Counter() for a in ("id","paths","fan","mixed")})
    build_shared=Counter()
    for r in raw["records"]:
        key=r["base"]
        src=sources[key]
        prj=src["project"]
        assert (r["id"],r["project"])==(src["q"],prj)
        order_schema=["id","paths","fan"]
        rng.shuffle(order_schema)
        assert r["build_order"]==order_schema
        adj=recent(src["history"])
        edges=sum(len(m) for m in adj.values())
        assert r["schemas"]["id"]["edge_rows"]==r["schemas"]["paths"]["edge_rows"]==edges
        assert r["schemas"]["fan"]["degree_rows"]==r["schemas"]["id"]["dict_rows"]==len(adj)
        scopes=("full","shared_eslint" if prj=="Eslint" else "disjoint","project/"+prj)
        for scope in scopes:
            for m,props in r["schemas"].items():
                vals={f:props[f] for f in ("bytes","build_ns")}
                assert vals["bytes"]>=4096 and vals["bytes"]%4096==0 and vals["build_ns"]>0
                stores[scope][m].update(vals)
                stores[scope]["mixed"].update(vals)
            build_shared[scope]+=r["common_graph_build_ns"]
        forms=["explicit","with_inferred"]
        rng.shuffle(forms)
        assert [x["how"] for x in r["queries"]]==forms
        for x in r["queries"]:
            h=x["how"]
            seq=list(ARMS)
            rng.shuffle(seq)
            rotations=[v[i:]+v[:i] for v in (seq,seq[::-1]) for i in range(4)]
            rng.shuffle(rotations)
            expected_query(x,src["inputs"][h],adj,rotations)
            for scope in scopes:
                panels[scope,h,"all"].append(x)
                panels[scope,h,"active" if x["anchor_count"] and x["eligible"] else "empty"].append(x)
    summaries={}
    for (scope,h,cut),rows in sorted(panels.items()):
        panel={m:[sum(x["blocks"][i]["ns"][m] for x in rows)/(32*1e6) for i in range(8)] for m in ARMS}
        pairs={}
        for arm,base in (("stream","id"),("stream","paths"),("mixed","stream"),("mixed","id")):
            ds=[v-c for v,c in zip(panel[arm],panel[base])]
            ratios=[v/c for v,c in zip(panel[arm],panel[base])]
            pairs[arm+"-"+base]=dict(delta_ms=quantiles(ds),ratio=quantiles(ratios),faster=sum(d<0 for d in ds))
        mode_counts={m:sum((Counter(x["counter"][m]) for x in rows),Counter()) for m in ARMS}
        summaries.setdefault(scope,{}).setdefault(h,{})[cut]=dict(n=len(rows),panel_ms={m:quantiles(v) for m,v in panel.items()},
                    counters=mode_counts,paired=pairs,routes=Counter(x["route"] for x in rows),
                    positive=sum(x["positive"] for x in rows),weight=sum(x["weight"] for x in rows))
    for h in job.HOW:
        assert summaries["disjoint"][h]["all"]["n"]==69 and summaries["full"][h]["all"]["n"]==87
    assert summaries["disjoint"]["explicit"]["active"]["n"]==23
    total=87*2*4*32*8
    return dict(sha256=sha256(file.read_bytes()).hexdigest(),environment=raw["environment"],snapshots=87,
                timed_exact_answers=total,sizes=stores,common_graph_build_ns=build_shared,panels=summaries)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,default=job.HERE)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts=audit(args.out/"measurements.json.gz")
    f=args.out/"results.json"
    if args.verify:
        assert job.s.prior.service.read(f)==facts
    else:
        job.s.prior.service.write(f,facts)
    for name in job.HOW:
        src=facts["panels"]["disjoint"][name]["all"]
        print(name,{m:round(v["median"],5) for m,v in src["panel_ms"].items()},src["routes"])
    print(facts["timed_exact_answers"],"exact timed results")
