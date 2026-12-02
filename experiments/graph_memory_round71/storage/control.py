"""One statement per user request, with and without a pinned read transaction."""
from collections import defaultdict
import random
import tempfile
from pathlib import Path
from time import perf_counter_ns

from engine import (HERE,LAYOUTS,PANELS,PLANS,STREAMS,STRIDE,audit_bounds,build,combine,connect,
                    data,load_rows,ordering,selected,unpack)
from measure import h,save,summary
from verify import orders

GROUPED_RAW="""SELECT b.g,e.file,s.w,s.j,e.pos FROM block b
 JOIN event s ON s.sid=b.sid AND s.j BETWEEN b.lo AND b.hi
 JOIN edge e ON e.sid=s.sid AND e.j=s.j WHERE b.wid=?"""


def fetch(db,plan,wid):
    if plan not in ("raw_replay","python_group"):
        return load_rows(db,plan,wid)
    rows=db.execute(GROUPED_RAW,(wid,)).fetchall()
    groups=[[] for _ in range(max(row[0] for row in rows)+1)]
    for g,file,w,j,pos in rows:
        groups[g].append((file,w,j*STRIDE-pos))
    if plan=="python_group":
        for g,edges in enumerate(groups):
            groups[g]=[(p,*v) for p,v in combine(edges).items()]
    return groups


def one(db,plan,wid,kind):
    groups=fetch(db,plan,wid)
    if kind=="bounds":
        return audit_bounds(groups)
    return ordering(groups,selected(wid,len(groups)))


def main():
    tables,window,skips=data(unpack(STREAMS))
    assert not skips
    with tempfile.TemporaryDirectory(prefix="r71-snapshot-",dir=HERE) as tmp:
        files={layout:Path(tmp)/(layout+".sqlite") for layout in LAYOUTS}
        for layout,file in files.items():
            build(file,layout,tables)
        dbs={(mode,layout):connect(file) for mode in ("autocommit","pinned") for layout,file in files.items()}
        for (mode,layout),db in dbs.items():
            if mode=="pinned":
                db.execute("BEGIN")
            db.execute("SELECT COUNT(*) FROM win").fetchall()
            assert db.in_transaction==(mode=="pinned")
        opts=list(dbs)
        audit=0
        for wid,(_,_,_,source,bounds) in window.items():
            reference,limits=orders(source,bounds)
            for mode in ("autocommit","pinned"):
                for plan in PLANS:
                    db=dbs[mode,plan if plan in LAYOUTS else "raw"]
                    groups=fetch(db,plan,wid)
                    assert all(ordering(groups,m)==y for m,y in reference.items())
                    assert audit_bounds(groups)==limits
                    audit+=len(reference)
                    for kind in ("bounds","one_mask"):
                        one(db,plan,wid,kind)
        times=defaultdict(list)
        raw=[]
        for rep in range(7):
            rng=random.Random(71074+rep)
            items=list(window)
            rng.shuffle(items)
            settings=[(m,p,k) for m in ("autocommit","pinned") for p in PLANS for k in ("bounds","one_mask")]
            rng.shuffle(settings)
            for mode,plan,kind in settings:
                db=dbs[mode,plan if plan in LAYOUTS else "raw"]
                values=[]
                for wid in items:
                    start=perf_counter_ns()
                    val=one(db,plan,wid,kind)
                    dt=perf_counter_ns()-start
                    del val
                    times[mode,window[wid][0],plan,kind].append(dt)
                    values.append(dt)
                raw.append(dict(round=rep,windows=items,mode=mode,plan=plan,kind=kind,ns=values))
        for db in dbs.values():
            db.close()
    stats={m:{p:{t:{k:summary(times[m,p,t,k]) for k in ("bounds","one_mask")} for t in PLANS} for p in PANELS}
           for m in ("autocommit","pinned")}
    save(HERE/"control-times.json.gz",raw)
    save(HERE/"control-results.json",dict(stats=stats,verified_orders=audit,queries=len(raw)*len(window),
                                         sha256=h(HERE/"control-times.json.gz")))
    for mode,panels in stats.items():
        for p,tt in panels.items():
            print(mode,p,[(name,[(round(s["p50_ns"]/1000,1),round(s["p95_ns"]/1000,1)) for s in t.values()]) for name,t in tt.items()])


if __name__=="__main__":
    main()
