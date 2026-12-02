"""Timed end-to-end single-window requests. Run with python -B measure.py on D."""
import gzip
import hashlib
import json
import platform
import random
import sqlite3
import statistics
import tempfile
from collections import defaultdict, Counter
from pathlib import Path
from time import perf_counter_ns

from engine import HERE, STREAMS, GROUPS, PANELS, LAYOUTS, PLANS, build, connect, data, query, unpack
from verify import run


def h(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    if path.suffix==".gz":
        path.write_bytes(gzip.compress(json.dumps(value,separators=(",",":"),sort_keys=True).encode(),mtime=0))
    else:
        path.write_bytes((json.dumps(value,indent=2,sort_keys=True)+"\n").encode())


def summary(xs):
    a=sorted(xs)
    idx=(len(a)-1)*.95
    lo=int(idx)
    return dict(n=len(a),p50_ns=statistics.median(a),p95_ns=a[lo]+(idx-lo)*(a[min(lo+1,len(a)-1)]-a[lo]))


def main():
    before=perf_counter_ns()
    tables,windows,skipped=data(unpack(STREAMS))
    parse=perf_counter_ns()-before
    assert not skipped, "64-bit scale limit reached; record omissions and independently replay these episodes"
    source={t:[] for t in PANELS}
    for wid,w in windows.items():
        source[w[0]].append(wid)
    frozen={(r["panel"],r["session"],r["stop"]):r for r in unpack(GROUPS) if r["policy"]=="between_reads"}
    assert len(frozen)==len(windows)
    build_times={k:[] for k in LAYOUTS}
    read_times=defaultdict(list)
    raw_times=[]
    dbinfo={}
    with tempfile.TemporaryDirectory(prefix="r71-db-",dir=HERE) as tmp:
        tmp=Path(tmp)
        for rep in range(5):
            ordered=LAYOUTS[rep%3:]+LAYOUTS[:rep%3]
            for layout in ordered:
                path=tmp/(f"trial{rep}-"+layout+".sqlite")
                build_times[layout].append(build(path,layout,tables))
                if rep<4:
                    path.unlink()
        dbs={k:connect(tmp/("trial4-"+k+".sqlite")) for k in LAYOUTS}
        for layout,db in dbs.items():
            names=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            dbinfo[layout]=dict(bytes=(tmp/("trial4-"+layout+".sqlite")).stat().st_size,
                                tables={name:db.execute("SELECT COUNT(*) FROM "+name).fetchone()[0] for name in names},
                                page_size=db.execute("PRAGMA page_size").fetchone()[0],
                                pages=db.execute("PRAGMA page_count").fetchone()[0],
                                freelist=db.execute("PRAGMA freelist_count").fetchone()[0])
        audit=run(dbs,windows,frozen,tables)
        for plan in PLANS:
            for wid in windows:
                for kind in ("bounds","one_mask"):
                    query(dbs.get(plan,dbs["raw"]),plan,wid,kind)
        for rep in range(7):
            rng=random.Random(71072+rep)
            seq=list(windows)
            rng.shuffle(seq)
            configs=[(plan,kind) for plan in PLANS for kind in ("bounds","one_mask")]
            # Different order each round and a common random traversal within the round.
            rng.shuffle(configs)
            for plan,kind in configs:
                db=dbs.get(plan,dbs["raw"])
                times=[]
                for wid in seq:
                    start=perf_counter_ns()
                    val=query(db,plan,wid,kind)
                    dt=perf_counter_ns()-start
                    del val
                    read_times[windows[wid][0],plan,kind].append(dt)
                    times.append(dt)
                raw_times.append(dict(round=rep,plan=plan,kind=kind,ns=times,windows=seq))
        for db in dbs.values():
            db.close()
    grouped={p:{m:{k:summary(read_times[p,m,k]) for k in ("bounds","one_mask")} for m in PLANS} for p in PANELS}
    facts=dict(input_sha256={"streams":h(STREAMS),"R71_groups":h(GROUPS)},parse_ns=parse,
               corpus={p:dict(windows=len(ids),
                        sessions=len({windows[i][1] for i in ids}),
                        groups=sum(len(windows[i][4]) for i in ids),
                        masks=sum(2**(len(windows[i][4])-1) for i in ids)) for p,ids in source.items()},
               rows=dbinfo,build={m:{k:summary([r[k] for r in trial]) for k in trial[0]} for m,trial in build_times.items()},
               query=grouped,audit=audit,omitted_64bit=skipped,sqlite=sqlite3.sqlite_version,python=platform.python_version(),
               machine=platform.machine(),processor=platform.processor(),platform=platform.platform(),rounds=7,seed=71072)
    save(HERE/"times.json.gz",dict(read=raw_times,build=build_times))
    facts["timing_sha256"]=h(HERE/"times.json.gz")
    save(HERE/"results.json",facts)
    print(facts["corpus"],facts["audit"])
    for k,v in dbinfo.items():
        print(k,v["bytes"],v["tables"],facts["build"][k]["total_ns"])
    for p,r in grouped.items():
        print(p,[(m,[(k,round(v["p50_ns"]/1000,1),round(v["p95_ns"]/1000,1)) for k,v in f.items()]) for m,f in r.items()])


if __name__=="__main__":
    main()
