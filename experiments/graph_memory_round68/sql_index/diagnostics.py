"""Additional inspection of the SQLite access paths and paired timing blocks."""
import argparse
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
import random
import sqlite3
from statistics import median
import tempfile
from bench import HERE,SEED,PLANS,load,write,workload,select_quantile
from layouts import create,payloads,LOOKUP,sql_for,respond

def main(verify):
    versions,ops,gold,states,traces=workload()
    clocks=load(HERE/"timings.json.gz")["clocks"]
    indexing={};versionmap={(r["trace"],r["start"]):r for r in versions}
    keys=[("budget_zero" if versionmap[o[:2]]["width"]==0 else "budget_positive",
           "older_events_present" if versionmap[o[:2]]["cold"] else "no_older_event") for o in ops]
    result={}
    for plan in PLANS:
        slices=defaultdict(list)
        for block,latencies in enumerate(clocks[plan]["query_ns"]):
            ids=list(range(len(ops)));random.Random(SEED+block).shuffle(ids)
            for i,t in zip(ids,latencies,strict=True):
                for group in keys[i]:
                    slices[group].append(t)
        result[plan]={group:dict(queries_per_block=len(times)//10,p50_us=median(times)/1000,p95_us=select_quantile(times,.95)/1000)
                      for group,times in slices.items()}
    paired={}
    for a,b in (("packed_minimum","packed_full"),("material_packed","packed_minimum"),("packed_full","normalized")):
        ratios=[sum(x)/sum(y) for x,y in zip(clocks[a]["query_ns"],clocks[b]["query_ns"],strict=True)]
        paired[a+"/"+b]=dict(ratios_by_block=ratios,median=median(ratios),blocks_faster=sum(r<1 for r in ratios),minimum=min(ratios),maximum=max(ratios))
    with tempfile.TemporaryDirectory(prefix="r68-sql-audit-",dir=HERE.parents[3]) as tmp:
        for plan in PLANS:
            path=Path(tmp)/(plan+".sqlite")
            data,stats=payloads(plan,versions)
            create(path,plan,data)
            db=sqlite3.connect(path)
            try:
                explain=[r[3] for r in db.execute("EXPLAIN QUERY PLAN "+LOOKUP,(0,0))]
                assert any("USING INDEX version" in x for x in explain)
                detail=list(explain)
                if plan=="normalized":
                    q=sql_for(2)
                    planrows=[r[3] for r in db.execute("EXPLAIN QUERY PLAN "+q,(0,1,1,1,1,1))]
                    assert any("SEARCH e USING PRIMARY KEY" in l for l in planrows),planrows
                    detail.extend(planrows)
                elif plan=="material_rows":
                    planrows=[r[3] for r in db.execute("EXPLAIN QUERY PLAN SELECT payload FROM ans WHERE v=? AND mask=? AND refill=?",(1,0,0))]
                    assert any("SEARCH ans USING PRIMARY KEY" in l for l in planrows)
                    detail.extend(planrows)
                indexing[plan]=dict(query_plan=detail,versions=db.execute("SELECT COUNT(*) FROM state").fetchone()[0],
                                    integrity=db.execute("PRAGMA integrity_check").fetchone()[0],
                                    bytes=path.stat().st_size)
            finally:
                db.close()
    out=dict(conditional_slices=result,paired_block_ratios=paired,sqlite=indexing)
    write(HERE/"diagnostics.json",out,verify)
    print(paired)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
