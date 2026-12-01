"""Reproduce the observed timeline, exact ordered predictions, writes and timings."""
import argparse
from collections import Counter,defaultdict
import gzip
import json
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
import tempfile
from time import perf_counter_ns

from journal import MODES, build, restore, versions
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"topk"))
from service import combine, full, top

R65=HERE.parents[1]/"graph_memory_round65/combined"
UNSEEN=HERE.parent/"unseen"
SEED=670212


def load(path):
    data=path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def store(path,value):
    compact=path.suffix==".gz"
    raw=(json.dumps(value,sort_keys=True,indent=None if compact else 2,
                    separators=(",",":") if compact else None)+"\n").encode()
    path.write_bytes(gzip.compress(raw,mtime=0) if compact else raw)


def observations(name,fresh):
    by=defaultdict(list)
    if name=="R65":
        end="predictions" if fresh else "stale"
        for key,r in load(R65/f"external-{end}.json.gz").items():
            trajectory,step=key.rsplit("/",1)
            by[trajectory].append((int(step),r["source"],r["pool"],r["keep"],tuple(r["search"]),tuple(r["imports"])))
    else:
        states=load(UNSEEN/"states.json.gz")
        for trajectory,proposals in load(UNSEEN/"forecasts.json.gz").items():
            for step,(source,latest,retained) in proposals.items():
                base,h,a,_,_=states[trajectory][str(source)]
                by[trajectory].append((int(step),source,len(base),h,tuple(latest if fresh else retained),tuple(a)))
    result=[]
    gaps=0
    for _,rows in sorted(by.items()):
        rows.sort()
        steps=[r[0] for r in rows]
        assert len(set(steps))==len(steps) and all(0<=src<step for step,src,*_ in rows)
        gaps+=sum(b-a-1 for a,b in zip(steps,steps[1:]))
        result.append(rows)
    if name=="R67":
        assert gaps==0
    return result,gaps


def costs(rows,mode):
    counts=Counter()
    nbytes=0
    for table,values in versions(rows,mode):
        counts[table]+=1
        nbytes+=sum(len(v) for v in values if isinstance(v,bytes))
    return dict(rows=sum(counts.values()),tables=dict(counts),blob_bytes=nbytes)


def restore_audit(groups,all_reads):
    ref=[v[1:] for rows in groups for v in rows]
    checks=0
    for payload in all_reads.values():
        assert payload==ref
        for (_,n,h,s,a),(_,pool,keep,search,imports) in zip(ref,payload,strict=True):
            for mask in range(4):
                first=search if mask&1 else ()
                second=imports if mask&2 else ()
                selected=combine(first,second)
                for k in (1,3,5):
                    brute=full((0,n,h,s if mask&1 else (),a if mask&2 else ()),k)
                    assert top(pool,keep,selected,k)==brute
                    checks+=1
    return checks


def summary(measured):
    out={}
    for label,blocks in measured.items():
        out[label]={m:median(b[m] for b in blocks) for m in MODES}
        if label!="build_ms":
            ratios=[b["whole"]/b["snapshots"] for b in blocks]
            rng=random.Random(SEED)
            boot=sorted(median(rng.choices(ratios,k=len(ratios))) for _ in range(10000))
            out[label]["whole_to_snapshots_median_ratio"]=median(ratios)
            out[label]["ratio_ci95"]=[boot[249],boot[9749]]
    return out


def evaluate(verify):
    raw=load(HERE/"timings.json.gz") if verify else {}
    result={}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".work-") as directory:
        folder=Path(directory)
        for tag in ("R65","R67"):
            for fresh in (True,False):
                name=tag+("-fresh" if fresh else "-stale")
                groups,gaps=observations(tag,fresh)
                keys=[(traj,v[0]) for traj,rows in enumerate(groups) for v in rows]
                shuffled=keys.copy()
                random.Random(SEED).shuffle(shuffled)
                rng=random.Random(SEED)
                last={}
                builds=[]
                trials=1 if verify else 7
                for b in range(trials):
                    measures={}
                    modes=list(MODES)
                    rng.shuffle(modes)
                    for m in modes:
                        file=folder/f"{name}-{b}-{m}.db"
                        db,elapsed=build(file,groups,m)
                        measures[m]=elapsed
                        if b+1==trials:
                            last[m]=(db,file.stat().st_size)
                        else:
                            db.close()
                    builds.append(measures)
                by_mode={m:restore(last[m][0],m,keys) for m in MODES}
                audited=restore_audit(groups,by_mode)
                amounts={m:dict(**costs(groups,m),database_bytes=last[m][1]) for m in MODES}
                if not verify:
                    samples={"build_ms":builds}
                    for label,order in (("ordered_ms",keys),("shuffled_ms",shuffled)):
                        original=dict(zip(keys,by_mode["snapshots"],strict=True))
                        want=[original[key] for key in order]
                        for m in MODES:
                            assert restore(last[m][0],m,order)==want
                        blocks=[]
                        for _ in range(11):
                            modes=list(MODES)
                            rng.shuffle(modes)
                            observed={}
                            for m in modes:
                                start=perf_counter_ns()
                                for _ in range(2):
                                    output=restore(last[m][0],m,order)
                                observed[m]=(perf_counter_ns()-start)/2e6
                                assert output==want
                            blocks.append(observed)
                        samples[label]=blocks
                    raw[name]=samples
                for db,_ in last.values():
                    db.close()
                result[name]=dict(states=len(keys),trajectories_with_forecast=len(groups),gaps=gaps,
                                  costs=amounts,ordered_topk_checks=audited,timings=summary(raw[name]))
    if verify:
        assert result==load(HERE/"results.json")
    else:
        store(HERE/"results.json",result)
        store(HERE/"timings.json.gz",raw)
        store(HERE/"runtime.json",dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version,
            os=platform.platform(),seed=SEED,build_blocks=7,query_blocks=11,passes=2))
    print("Verified",sum(v["ordered_topk_checks"] for v in result.values()),"ordered projections.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    evaluate(cli.parse_args().verify)
