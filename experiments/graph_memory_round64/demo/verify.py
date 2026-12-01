"""Audit the read-only UI against released ranks and against retracted pre-label source projections."""
import argparse
from collections import Counter
from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3

from serve import DEFAULT, HERE, OLD, ROUND, cases, connect, inspect, ranker


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def audit():
    tasks=read(OLD/"codenib"/"inputs.json.gz")
    ranks=read(OLD/"codenib"/"ranks.json.gz")
    guarded=read(ROUND/"depth"/"ranks.json.gz")["codenib"]
    labels=read(OLD/"codenib"/"source_audit"/"canonical.json.gz")
    counts=Counter()
    def deny_gold(action,table,*rest):
        return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_READ and table in {"gold","denominator"} else sqlite3.SQLITE_OK
    with closing(connect()) as db:
        assert {v["id"] for v in cases(db)}==set(tasks)
        for q,row in tasks.items():
            db.set_authorizer(deny_gold)
            for mode in ("native","history","path","path_history","guard"):
                view=inspect(db,q,mode,set())
                expected=guarded[q]["guard"] if mode=="guard" else ranks[q][mode]
                assert view["order"]==expected and "evaluation" not in view
                assert view["paths"]==row["paths"] and view["anchors"]==row["anchors"]
                expected_events=[(a,v[0],v[1],v[2]) for a,items in zip(row["anchors"],row["events"],strict=True) for v in items]
                assert [(v["anchor"],v["sha"],v["size"],v["candidates"]) for v in view["events"]]==expected_events
                counts["full_rank_tables"]+=1
            shas=sorted({rev for slots in row["events"] for rev,_,_ in slots})
            cuts={tuple(shas),tuple(shas[::2])}|{(rev,) for rev in shas}
            for cut in sorted(cuts):
                removed=set(cut)
                selected=[[e for e in slots if e[0] not in removed] for slots in row["events"]]
                predicted,_=ranker.build_row(q,dict(paths=row["paths"],anchors=row["anchors"],events=selected))
                view=inspect(db,q,"path_history",removed)
                assert view["order"]==predicted["path_history"]
                protected=inspect(db,q,"guard",removed)["order"]
                assert set(protected[:10])==set(predicted["history"][:10])
                assert set(protected[10:])==set(predicted["history"][10:])
                if set(shas)==removed:
                    assert view["order"]==ranks[q]["path"]
                counts["retraction_states"]+=1
            db.set_authorizer(None)
            result=inspect(db,q,"path_history",set(),True)
            gold=set(labels[q]["gold_files"])
            info=result["evaluation"]
            assert info["n"]==len(gold)
            assert info["gold"]==[i for i,p in enumerate(row["paths"]) if p in gold]
            for k in (5,10):
                assert info["hits"+str(k)]==len(gold.intersection(row["paths"][i] for i in result["order"][:k]))
            counts["gold_rows_checked"]+=1
        a=inspect(db,DEFAULT,"path_history",set())
        target=a["paths"].index("packages/playwright-core/src/tools/dashboard/dashboardApp.ts")
        revoke={i["sha"] for i in a["events"]}
        assert target==15 and a["order"].index(target)==0
        assert inspect(db,DEFAULT,"path_history",revoke)["order"].index(target)==8
    return dict(counts=counts,start_case=DEFAULT,original_position=16,full_position=1,retracted_position=9)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify",action="store_true")
    a=p.parse_args()
    res=audit()
    path=HERE/"check.json"
    if a.verify:
        assert res==json.loads(path.read_bytes())
    else:
        path.write_text(json.dumps(res,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    print(res)
