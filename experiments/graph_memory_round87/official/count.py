"""An outcome-blind encoder using two-bit support counts instead of three-bit membership masks."""
from collections import Counter
import gzip
import json
from pathlib import Path
import numpy as np

from archive import Archive, replay
from audit import audit
from evaluate import R56, PRED, read, SOURCES, store

HERE=Path(__file__).resolve().parent
COUNTERS=("count","count_tail")

def measure():
    roster=read(R56/"roster.json")
    catalog=read(R56/"catalog.json.gz")
    ranks=read(R56/"publisher.json.gz")
    baseline=read(PRED)
    items={}
    for q,r in sorted(roster.items()):
        if not r["eligible"]:
            continue
        paths=catalog[r["base"]]
        ids={p:i for i,p in enumerate(paths)}
        lists=[[ids[p] for p in ranks[q][s]] for s in SOURCES]
        archive=Archive(lists)
        orig=baseline[q]
        items[q]={}
        for width in (orig["width"],8):
            counters={}
            reference=orig["cost"][str(width)]["floor"]
            for method in COUNTERS:
                answer=replay(archive,method,width,5)
                assert [paths[i] for i in answer.pop("answer")]==orig["ranking"][:5]
                if method=="count_tail":
                    assert (answer["rounds"],answer["entries"])==(reference["rounds"],reference["entries"])
                    assert answer["bytes"]<=reference["bytes"]
                counters[method]=answer
            items[q][str(width)]=counters
    repo=[roster[q]["repo"] for q in items]
    names=sorted(set(repo))
    code=[names.index(p) for p in repo]
    draws=np.random.default_rng(870114).integers(len(names),size=(10000,len(names)))
    counts=np.bincount(code)[draws].sum(1)
    result={}
    for w in ("2","8"):
        all_arms=["nra","both","floor",*COUNTERS]
        def row(q,m):
            return items[q][w][m] if m in COUNTERS else baseline[q]["cost"][w][m]
        totals={m:{v:sum(row(q,m)[v] for q in items) for v in ("bytes","rounds","entries")} for m in all_arms}
        comparisons={}
        for m,n in (("floor","count_tail"),("nra","count_tail"),("count","count_tail")):
            for overhead in (0,8):
                def charge(q,arm):
                    entry=row(q,arm)
                    return entry["bytes"]+overhead*entry["rounds"]
                delta=[charge(q,m)-charge(q,n) for q in items]
                sample=np.bincount(code,weights=delta)[draws].sum(1)/counts
                comparisons[f"{m}-{n}/{overhead}"]=dict(mean=float(np.mean(delta)),ci95=np.quantile(sample,[.025,.975]).tolist(),
                                                        wins=sum(x>0 for x in delta),ties=sum(x==0 for x in delta),
                                                        losses=sum(x<0 for x in delta))
        result[w]=dict(sums=totals,contrasts=comparisons)
    return items,dict(costs=result,bounds_audit=audit(COUNTERS),n=len(items))

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    items,results=measure()
    store(HERE/"count_items.json.gz",items,args.verify)
    store(HERE/"count_results.json",results,args.verify)
    print(results["costs"]["2"])
    print(results["bounds_audit"])
