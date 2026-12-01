"""Replay projected navigation memory in SQLite and benchmark exact top-k requests."""
import argparse
from hashlib import sha256
import gzip
from itertools import permutations
import json
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
import tempfile
from time import perf_counter_ns

from service import LAYOUT, PLANS, combine, create, full, serve, top

HERE=Path(__file__).resolve().parent
DATA=HERE.parents[1]/"graph_memory_round65/combined"
DEPTHS=(1,2,3,5,10)
BLOCKS=15
PASSES=3
SEED=670033


def read(path):
    data=path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def store(path,value):
    compact=path.suffix==".gz"
    raw=(json.dumps(value,sort_keys=True,indent=None if compact else 2,
                    separators=(",",":") if compact else None)+"\n").encode()
    path.write_bytes(gzip.compress(raw,mtime=0) if compact else raw)


def exhaustive():
    checked=0
    for size in range(8):
        for keep in range(size+1):
            mobile=range(keep+1,size+1)
            options=[p for n in range(3) for p in permutations(mobile,n)]
            for search in options:
                for imports in options:
                    record=(0,size,keep,search,imports)
                    for k in range(size+2):
                        slots=min(2,max(0,min(size,k)-keep))
                        selected=() if not slots else (search if len(search)>=slots else combine(search,imports))
                        assert full(record,k)==top(size,keep,selected,k)
                        checked+=1
    return checked


def inputs(cohort,window):
    ending="predictions" if window=="fresh" else "stale"
    path=DATA/f"{cohort}-{ending}.json.gz"
    bank=read(path)
    records=[]
    for i,(query,r) in enumerate(sorted(bank.items())):
        channels=(tuple(r["search"]),tuple(r["imports"]))
        assert all(len(s)<=2 and len(set(s))==len(s) for s in channels)
        assert all(r["keep"]<p<=r["pool"] for s in channels for p in s)
        records.append((i,r["pool"],r["keep"],*channels))
    keys=sorted(bank)
    return records,keys,sha256(path.read_bytes()).hexdigest()


def summary(times):
    ratios=[v["conditional"]/v["packed"] for v in times]
    rng=random.Random(SEED+1)
    draws=sorted(median(rng.choices(ratios,k=BLOCKS)) for _ in range(10000))
    return dict(blocks=len(times),median_panel_ms={m:median(b[m] for b in times) for m in PLANS},
                paired_conditional_to_packed_ratio=median(ratios),ratio_ci95=[draws[249],draws[9749]],
                faster_blocks=sum(x<1 for x in ratios))


def run(verify):
    claims={}
    timings={} if not verify else read(HERE/"timings.json.gz")
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".work-") as directory:
        for cohort in ("development","external"):
            observed={r["q"]:r for r in read(DATA/f"{cohort}-grades.json.gz")}
            for window in ("fresh","stale"):
                records,keys,checksum=inputs(cohort,window)
                name=f"{cohort}-{window}"
                links={}
                builds={}
                for layout in dict.fromkeys(LAYOUT.values()):
                    path=Path(directory)/f"{name}-{layout}.sqlite"
                    db,cost=create(path,records,layout)
                    links[layout]=db
                    builds[layout]=dict(main_file_bytes=path.stat().st_size,creation_ms=cost/1e6)
                states=[(i,n,k) for i,n,k,_,_ in records]
                groups={"all":list(range(len(keys))),
                        "opens":[i for i,q in enumerate(keys) if q in observed]}
                assert len(groups["opens"])==(528 if cohort=="development" else 179)
                info=dict(sha256=checksum,n_states=len(keys),n_opens=len(groups["opens"]),
                          file_bytes={k:v["main_file_bytes"] for k,v in builds.items()},depths={})
                for k in DEPTHS:
                    expected=[full(row,k) for row in records]
                    panels={}
                    for label,indices in groups.items():
                        cases=[states[i] for i in indices]
                        metrics={}
                        for mode in PLANS:
                            meter=[0,0]
                            got=serve(links[LAYOUT[mode]],mode,cases,k,meter)
                            assert got==[expected[i] for i in indices],(name,k,mode,label)
                            metrics[mode]=dict(lookups=meter[0],value_bytes=meter[1])
                        panels[label]=metrics
                    info["depths"][str(k)]=panels
                if window=="fresh":
                    for i in groups["opens"]:
                        r=observed[keys[i]]
                        base=r["ranks"]["base"]
                        truth=r["ranks"]["combined"]
                        k=3
                        returned=full(records[i],k)
                        assert (0<truth<=k)==(base in returned)
                # Latency endpoints cover every state; selected actual opens are audited separately.
                dbsizes=info["file_bytes"]
                if not verify:
                    gen=random.Random(SEED)
                    series=[]
                    for _ in range(BLOCKS):
                        methods=list(PLANS)
                        gen.shuffle(methods)
                        times={}
                        for m in methods:
                            start=perf_counter_ns()
                            for _ in range(PASSES):
                                out=serve(links[LAYOUT[m]],m,states,3)
                            times[m]=(perf_counter_ns()-start)/(1e6*PASSES)
                            assert len(out)==len(states)
                        series.append(times)
                    timings[name]=dict(raw_block_ms=series,builds=builds)
                raw=timings[name]
                assert dbsizes=={p:v["main_file_bytes"] for p,v in raw["builds"].items()}
                info["timing_at_3"]=summary(raw["raw_block_ms"])
                for db in links.values():
                    db.close()
                claims[name]=info
    claims["synthetic_order_checks"]=exhaustive()
    claims["depths"]=list(DEPTHS)
    if verify:
        assert claims==read(HERE/"results.json")
    else:
        store(HERE/"timings.json.gz",timings)
        store(HERE/"results.json",claims)
        store(HERE/"runtime.json",dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version,
             os=platform.platform(),seed=SEED,blocks=BLOCKS,passes=PASSES))
    print("Exact top-k and projected SQLite costs verified for all four workloads.")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify",action="store_true",help="Recompute all exact outputs and costs; summarize archived timings")
    run(p.parse_args().verify)
