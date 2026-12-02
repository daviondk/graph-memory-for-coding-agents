"""Evaluate the frozen hybrid and two strong controls across old and new sessions."""
import argparse
from collections import Counter
import gzip

import numpy as np

from layout import HERE, Hybrid, InternPool, restore
from row_storage import CompleteRows
from routes import Client, compact, inputs, previous
from server import Server
import transfer_io


def states_valid(plan, originals):
    rows,parts=restore(plan.serialize(),plan.widths)
    assert rows==plan.unpack() and parts==plan.sketches
    assert all(previous.unraw(raw,plan.widths[k])==originals[k] for k,raw in rows)


def replay(records):
    plans={"HybridLRU":Hybrid("LRU"),"MaxSaving":Hybrid("MaxSaving"),
           "PlusBoth":CompleteRows("PlusByte",128),"InternPool":InternPool(128)}
    servers={"PlusByte":Server("PlusByte"),"Fused":Server("Fused")}
    writers={mode:Client(mode) for mode in servers}
    originals=[]
    reads=answers=0
    try:
        for i,(words,calls) in enumerate(records):
            row=tuple(words)
            originals.append(row)
            for m,writer in writers.items():
                servers[m].write(i,row,writer.write(row,replies=True))
            for plan in plans.values():
                plan.write(row)
                if isinstance(plan,Hybrid):
                    states_valid(plan,originals)
            for step,q in calls:
                oracle=[(k,w) for k,w in enumerate(originals) if q in w]
                reads+=1
                answers+=len(oracle)
                for name,plan in plans.items():
                    s=servers["Fused" if name=="InternPool" else "PlusByte"]
                    assert plan.read(q,s)==oracle,(step,name)
                    if isinstance(plan,Hybrid):
                        states_valid(plan,originals)
        physical={m:s.finish() for m,s in servers.items()}
        assert physical["Fused"].get("selects",0)==plans["InternPool"].metrics["sql"]
        assert physical["PlusByte"].get("selects",0)==sum(plans[n].metrics["sql"] for n in plans if n!="InternPool")
    finally:
        for s in servers.values():
            s.db.close()
    counts={}
    for name,p in plans.items():
        m=p.metrics
        assert m["reads"]==reads
        m["exchange"]=16*m["sql"]+8*m["rows"]+m["blob"]
        counts[name]=dict(m)
    storage={m:{k:spec.get(k,0) for k in ("archive_bytes","postings","variant_blob_bytes","variants","ref_bytes_model","db_bytes")}
             for m,spec in physical.items()}
    return dict(reads=reads,answers=answers,methods=counts,storage=storage)


def summarize(rows):
    active=[r for r in rows if r["reads"]]
    groups=sorted({r["project"] for r in active})
    ids=[groups.index(r["project"]) for r in active]
    draws=np.random.default_rng(850703).integers(len(groups),size=(10000,len(groups))) if len(groups)>1 else []
    totals={}
    contrasts={}
    for name in ("InternPool","PlusBoth","HybridLRU","MaxSaving"):
        met=sum((Counter(r["methods"][name]) for r in rows),Counter())
        met["peak_client"]=max((r["methods"][name].get("peak_client",0) for r in rows),default=0)
        totals[name]=dict(met)
    for name in ("HybridLRU","MaxSaving"):
        for control in ("InternPool","PlusBoth"):
            if not active:
                continue
            diff=np.array([(r["methods"][name]["exchange"]-r["methods"][control]["exchange"])/r["reads"] for r in active])
            z=dict(mean=float(diff.mean()),better=int(sum(diff<0)),tie=int(sum(diff==0)),worse=int(sum(diff>0)))
            if len(groups)>1:
                b=np.bincount(ids,weights=diff)[draws].sum(axis=1)/np.bincount(ids)[draws].sum(axis=1)
                z["ci"]=np.quantile(b,[.025,.975]).tolist()
            contrasts[name+"-"+control]=z
    physical={m:dict(sum((Counter(r["storage"][m]) for r in rows),Counter())) for m in ("Fused","PlusByte")}
    return dict(sessions=len(rows),tasks=len(active),projects=len(groups),reads=sum(r["reads"] for r in rows),
                answers=sum(r["answers"] for r in rows),costs=totals,contrasts=contrasts,storage=physical)


def spring_new():
    meta=transfer_io.read(HERE/"catalog.json.gz")["selected"]
    for sid,records in sorted(transfer_io.read(HERE/"inputs.json.gz").items()):
        v=meta[sid]
        yield "Spring"+str(v["run"]),sid,v["task"],v["project"],not v["prior_project"],records


def save(name,val,verify):
    path=HERE/name
    if verify:
        assert transfer_io.read(path)==val,name
    else:
        body=compact(val)+b"\n"
        with path.open("xb") as f:
            f.write(gzip.compress(body,mtime=0) if name.endswith(".gz") else body)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    streams=[(p,i,t,o,False,r) for p,i,t,o,r in inputs()]
    streams+=[("Spring"+p,i,t,o,b,r) for p,i,t,o,b,r in transfer_io.sessions()]
    streams+=list(spring_new())
    old=transfer_io.read(HERE.parent/"controls/task_metrics.json.gz")
    previous_costs=transfer_io.read(HERE.parent/"placement/task_metrics.json.gz")
    ledger={}
    for panel,sid,task,project,new,records in streams:
        k=panel+"/"+sid
        data=replay(records)
        if k in old:
            for m,prev in [("InternPool",old[k]["InternPool"]),("PlusBoth",previous_costs[k]["arms"]["PlusBoth"])]:
                assert all(data["methods"][m].get(f,0)==prev.get(f,0) for f in ("sql","rows","blob","exchange","peak_client"))
        ledger[k]=dict(panel=panel,task=task,project=project,new=new,**data)
    summary={}
    for panel in sorted({r["panel"] for r in ledger.values()}):
        group=[r for _,r in sorted(ledger.items()) if r["panel"]==panel]
        summary[panel+"/all"]=summarize(group)
        if panel.startswith("Spring"):
            for name,new in (("new",True),("seen",False)):
                summary[panel+"/"+name]=summarize([r for r in group if r["new"]==new])
    save("task_metrics.json.gz",ledger,args.verify)
    save("results.json.gz",summary,args.verify)
    for run in transfer_io.read(HERE/"catalog.json.gz")["runs"]:
        z=summary["Spring"+str(run)+"/new"]
        print("Run",run,z["reads"],z["contrasts"])


if __name__=="__main__":
    main()
