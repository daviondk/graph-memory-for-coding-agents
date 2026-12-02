"""Post-primary matched access experiment for the singleton shortcut; independent timing series."""
from collections import defaultdict
from contextlib import closing
import gzip
import json
from pathlib import Path
import random
from statistics import median
import tempfile
from time import perf_counter_ns

from physical import ALL, create, decode_all, execute, open_read
from study import HERE, load, q95, save


def full_shortcut(db, op):
    data = db.execute(ALL,(op,)).fetchone()[0]
    h,size=data[:2]
    if h and data[2]==1 and data[3]==0:
        start=2+2*h
        return (int.from_bytes(data[start:start+size],"little"),)
    return decode_all(data,1,False)[0]


def run(verify):
    source=load()
    reference=json.loads(gzip.decompress((HERE/"logical.json.gz").read_bytes()))
    path_timing=HERE/"singleton-times.json.gz"
    measured=json.loads(gzip.decompress(path_timing.read_bytes())) if verify else []
    by_method=defaultdict(list)
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".sqlite-single-") as directory:
        path=Path(directory)/"same.sqlite"
        info=create(path,source)
        with closing(open_read(path)) as db:
            rng=random.Random(73092)
            jobs=[(i,m) for i in range(1,len(source)+1) for m in range(2)]
            seen=0
            for phase in range(6):
                rng.shuffle(jobs)
                for i,m in jobs:
                    if verify:
                        # Re-run each plan once and replay the recorded shuffled measurements.
                        if phase:
                            orig=measured[seen]
                            assert orig[:3]==[phase,i,m] and orig[3]>0
                            dt=orig[3]
                        else:
                            out=full_shortcut(db,i) if m==0 else execute(db,i,1,"blob_singleton")[0]
                            assert out==source[i-1][3][:1]
                    else:
                        t=perf_counter_ns()
                        out=full_shortcut(db,i) if m==0 else execute(db,i,1,"blob_singleton")[0]
                        dt=perf_counter_ns()-t
                        assert out==source[i-1][3][:1]
                        if phase:measured.append([phase,i,m,dt])
                    if phase:
                        by_method[m,i].append(dt/1000)
                        seen+=1
            assert seen==len(measured)==18110
    if not verify:
        save("singleton-times.json.gz",measured,False)
    summary={}
    for m,name in enumerate(("select_singleton","blob_singleton")):
        vals=[median(by_method[m,i]) for i in range(1,len(source)+1)]
        assert all(len(by_method[m,i])==5 for i in range(1,len(source)+1))
        total_bytes=sum(r["snapshot_bytes"] if m==0 else r["plans"]["1"]["blob_singleton"]["payload_bytes"] for r in reference)
        summary[name]=dict(p50_us=round(median(vals),3),p95_us=round(q95(vals),3),payload_bytes=total_bytes)
    result=dict(n=len(source),calls=len(measured),plans=summary,seed=73092,archive=info)
    save("singleton.json",result,verify)
    print(result)


if __name__=="__main__":
    import sys
    run("--verify" in sys.argv)

