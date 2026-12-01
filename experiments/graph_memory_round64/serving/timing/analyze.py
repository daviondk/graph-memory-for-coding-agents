"""Verify the frozen panel and randomized measurements, then compute paired timing summaries."""
import argparse
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import itertools
import json
from pathlib import Path
import random

HERE=Path(__file__).resolve().parent
DISPATCH=HERE.parent.parent/"dispatch"
ARMS=("json","bind","temp")
N=12


def read(f):
    b=f.read_bytes()
    return json.loads(gzip.decompress(b) if f.suffix==".gz" else b)


def digest(value):
    packed=json.dumps(sorted(value.items()),ensure_ascii=False,separators=(",",":")).encode()
    return sha256(packed).hexdigest()


def roster():
    cases=defaultdict(lambda:defaultdict(list))
    for pool in ("base06","base4"):
        source=read(DISPATCH/(pool+"-inputs.json.gz"))
        assert len(source)==345
        for q,row in source.items():
            anchors=set(row["anchors"])
            active=bool(anchors and any(p not in anchors for p in row["paths"]))
            expected=Counter(row["paths"][i] for window in row["events"] for observation in window for i in observation[2])
            cases[row["base"]][pool,active].append([q,digest(expected)])
    return cases


def stats(xs):
    a=sorted(xs)
    def quant(p):
        loc=(len(a)-1)*p
        i=int(loc)
        return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(loc-i)
    return dict(median=quant(.5),q1=quant(.25),q3=quant(.75),min=a[0],max=a[-1])


def summarize(path):
    raw=read(path)
    assert raw["blocks"]==N and raw["inner_repeats"]==16 and raw["seed"]==640317
    groups=roster()
    rows=iter(raw["groups"])
    panel=defaultdict(lambda: {arm:[0]*N for arm in ARMS})
    qcounts=Counter()
    shapes=Counter()
    rng=random.Random(raw["seed"])
    order=sorted(groups)
    rng.shuffle(order)
    for base in order:
        kinds=sorted(groups[base])
        rng.shuffle(kinds)
        for pool,active in kinds:
            g=next(rows)
            assert base==g["base"] and pool==g["pool"] and active==g["active"]
            assert g["queries"]==groups[base][pool,active]
            orders=list(itertools.permutations(ARMS))*2
            rng.shuffle(orders)
            assert [tuple(x["order"]) for x in g["blocks"]]==orders
            for scope in ("all","active" if active else "empty"):
                p=panel[pool,scope]
                qcounts[pool,scope]+=len(g["queries"])
                shapes[pool,scope]+=1
                for i,b in enumerate(g["blocks"]):
                    assert set(b["ns"])==set(ARMS) and all(type(x) is int and x>0 for x in b["ns"].values())
                    for arm,ns in b["ns"].items():
                        p[arm][i]+=ns
    assert next(rows,None) is None
    pools={}
    for (pool,scope),p in sorted(panel.items()):
        n=qcounts[pool,scope]
        assert n=={"all":345,"active":240,"empty":105}[scope]
        ms={arm:[t/(16*1e6) for t in values] for arm,values in p.items()}
        contrast={}
        for other in ("bind","temp"):
            deltas=[j-c for j,c in zip(ms["json"],ms[other])]
            ratios=[j/c for j,c in zip(ms["json"],ms[other])]
            contrast["json_minus_"+other]={"delta_panel_ms":stats(deltas),"ratio":stats(ratios),
                                           "json_faster_blocks":sum(d<0 for d in deltas),
                                           "block_deltas_ms":deltas}
        pools.setdefault(pool,{})[scope]=dict(n=n,groups=shapes[pool,scope],panel_ms={m:stats(xs) for m,xs in ms.items()},
                  panel_block_ms=ms,contrasts=contrast)
    calls=sum(len(g["queries"])*N*16*3 for g in raw["groups"])
    assert calls==397440
    return dict(raw_sha256=sha256(path.read_bytes()).hexdigest(),blocks_per_group=N,
                timed_materialized_answers=calls,physical_query_groups=len(raw["groups"]),
                warmup_materialized_answers=sum(len(g["queries"])*3*2 for g in raw["groups"]),
                timer_intervals=len(raw["groups"])*3*N,environment=raw["environment"],pools=pools)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,default=HERE)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts=summarize(args.out/"measurements.json.gz")
    path=args.out/"results.json"
    if args.verify:
        assert read(path)==facts
    else:
        path.write_bytes((json.dumps(facts,sort_keys=True,indent=2)+"\n").encode())
    print(facts["timed_materialized_answers"],"paired API outputs")
    for pool,v in facts["pools"].items():
        print(pool,{a:s["median"] for a,s in v["all"]["panel_ms"].items()})
