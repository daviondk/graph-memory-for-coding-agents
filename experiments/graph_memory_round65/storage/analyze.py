"""Reconstruct the source graph and verify outputs, physical rows, counters and the timing design."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import random

import stores as s
import workloads as wl

HERE=s.HERE
ARMS=("id","paths","stream","cards","hybrid")


def quantiles(xs):
    a=sorted(xs)
    def value(p):
        loc=(len(a)-1)*p
        i=int(loc)
        return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(loc-i)
    return dict(median=value(.5),q1=value(.25),q3=value(.75),min=a[0],max=a[-1])


def verify_graph(history):
    adj=defaultdict(Counter)
    accepted=Counter()
    for _,size,paths in history:
        if not 2<=size<=20:
            continue
        for anchor in paths:
            if accepted[anchor]<8:
                accepted[anchor]+=1
                adj[anchor].update(p for p in paths if p!=anchor)
    return adj


def balance(rng):
    seq=list(ARMS)
    rng.shuffle(seq)
    rotations=[]
    for a in (seq,seq[::-1]):
        rotations.extend([a[i:]+a[:i] for i in range(len(a))])
    rng.shuffle(rotations)
    assert all(Counter(o[k] for o in rotations)=={a:2 for a in ARMS} for k in range(5))
    return rotations


def verify_case(items,adj,size,physical):
    expected_counts={arm:Counter(dict(sql_calls=0,sql_rows=0,blob_bytes=0)) for arm in ARMS}
    hashes=[]
    for q,a,c,expected in items:
        found=Counter()
        large=Counter()
        distinct=set(a)&set(adj)
        in_pool=set(c)
        bulky={p for p in distinct if len(adj[p])>20 or size[p]>2048}
        for key in distinct:
            for n,w in adj[key].items():
                if n in in_pool:
                    found[n]+=w
                    if key in bulky:
                        large[n]+=w
        assert found==Counter(expected),(q,found,expected)
        hashes.append([q,s.prior.fingerprint(dict(found))])
        if not a or not c:
            continue
        for arm in ("id","paths"):
            expected_counts[arm].update(dict(sql_calls=1,sql_rows=len(found)))
        expected_counts["stream"].update(dict(sql_calls=1,sql_rows=sum(len(adj[p]) for p in distinct)))
        expected_counts["cards"].update(dict(sql_calls=1,sql_rows=len(distinct),blob_bytes=sum(size[p] for p in distinct)))
        expected_counts["hybrid"].update(dict(sql_calls=1+int(bool(bulky)),sql_rows=len(distinct)+len(large),
                                               blob_bytes=sum(size[p] for p in distinct-bulky)))
    assert hashes==physical["queries"] and expected_counts==physical["counters"]


def checkset(raw,tag):
    cases,histories=wl.real() if tag=="public" else wl.stress()
    obj=raw[tag]
    rng=random.Random(raw["seed"]+int(tag=="stress"))
    bases=sorted(cases)
    rng.shuffle(bases)
    groups=iter(obj["groups"])
    panel=defaultdict(lambda:{a:[0]*10 for a in ARMS})
    counter=defaultdict(lambda:{a:Counter() for a in ARMS})
    bypool=Counter()
    sizes={a:Counter() for a in s.SCHEMAS}
    blocks=0
    for base in bases:
        build=list(s.SCHEMAS)
        rng.shuffle(build)
        b=obj["bases"][base]
        assert b["build_order"]==build and b["split_bytes"]==sum(p["bytes"] for p in b["schemas"].values())
        assert b["split_bytes"]<=150*1024**2
        adj=verify_graph(histories[base])
        extent={a:len(json.dumps(dict(sorted(es.items())),ensure_ascii=False,separators=(",",":")).encode()) for a,es in adj.items()}
        bulky={a for a in adj if len(adj[a])>20 or extent[a]>2048}
        edges=sum(len(v) for v in adj.values())
        assert b["anchors"]==len(adj) and b["pairs"]==edges and b["weights"]==sum(sum(m.values()) for m in adj.values())
        public_count=(len(adj),edges,0,0,0)
        expected={
            "id":public_count,"paths":(0,edges,0,0,0),"cards":(0,0,len(adj),0,sum(extent.values())),
            "hybrid":(0,sum(len(adj[a]) for a in bulky),len(adj),len(bulky),sum(extent[a] for a in adj if a not in bulky))}
        for schema,row in b["schemas"].items():
            triple=tuple(row[k] for k in ("dict_rows","edge_rows","card_rows","external_cards","payload_bytes"))
            assert triple==expected[schema]
            assert row["bytes"]%4096==0 and row["build_ns"]>0
            sizes[schema].update(row)
        keys=sorted(cases[base])
        rng.shuffle(keys)
        for pool,active in keys:
            g=next(groups)
            assert (g["base"],g["pool"],g["active"])==(base,pool,active)
            items=cases[base][pool,active]
            verify_case(items,adj,extent,g)
            order=balance(rng)
            assert [r["order"] for r in g["blocks"]]==order
            blocks+=len(order)
            scopes=("all","active" if active else "empty") if tag=="public" else ("all",)
            for scope in scopes:
                p=panel[pool,scope]
                bypool[pool,scope]+=len(items)
                for arm,v in g["counters"].items():
                    counter[pool,scope][arm].update(v)
                for i,rec in enumerate(g["blocks"]):
                    assert set(rec["ns"])==set(ARMS) and all(type(n) is int and n>0 for n in rec["ns"].values())
                    for arm,ns in rec["ns"].items():
                        p[arm][i]+=ns
    assert next(groups,None) is None
    pools={}
    for (pool,scope),p in sorted(panel.items()):
        n=bypool[pool,scope]
        assert n==({"all":345,"active":240,"empty":105}[scope] if tag=="public" else 1)
        ms={arm:[x/(16*1e6) for x in blocks] for arm,blocks in p.items()}
        pairs={}
        for arm in ARMS:
            for ref in ("id","paths","hybrid"):
                if ref==arm: continue
                ds=[v-r for v,r in zip(ms[arm],ms[ref])]
                ratios=[v/r for v,r in zip(ms[arm],ms[ref])]
                pairs[arm+"-"+ref]=dict(delta_ms=quantiles(ds),ratio=quantiles(ratios),faster=sum(d<0 for d in ds))
        pools.setdefault(pool,{})[scope]=dict(n=n,median_panel_ms={a:quantiles(v) for a,v in ms.items()},
                                              paired=pairs,counters=counter[pool,scope])
    return dict(bases=len(bases),groups=len(obj["groups"]),timed_groups=blocks,
                timed_answers=sum(n for (p,g),n in bypool.items() if g=="all")*16*10*5,
                max_temp_sql_bytes=max(b["split_bytes"] for b in obj["bases"].values()),sizes=sizes,
                by_base={b:obj["bases"][b] for b in obj["bases"]} if tag=="stress" else {},
                common_graph_build_ns=sum(b["graph_build_ns"] for b in obj["bases"].values()),pools=pools)


def analyze(path):
    raw=s.prior.service.read(path)
    assert raw["blocks"]==10 and raw["inner"]==16 and raw["seed"]==650317 and raw["unit_checks"]==25
    out=dict(sha256=sha256(path.read_bytes()).hexdigest(),environment=raw["environment"])
    for kind in ("public","stress"):
        out[kind]=checkset(raw,kind)
    return out


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,default=HERE)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts=analyze(args.out/"measurements.json.gz")
    file=args.out/"results.json"
    if args.verify:
        assert s.prior.service.read(file)==facts
    else:
        s.prior.service.write(file,facts)
    for k,data in facts["public"]["pools"].items():
        print(k,{a:round(v["median"],5) for a,v in data["all"]["median_panel_ms"].items()})
    print(facts["public"]["timed_answers"],facts["stress"]["timed_answers"],"exact timed results")
