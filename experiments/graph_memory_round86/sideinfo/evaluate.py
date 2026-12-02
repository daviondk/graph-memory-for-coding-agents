"""Evaluate the frozen response codecs with an independent server and client dictionary."""
import argparse
from collections import Counter
from pathlib import Path
import sys
import numpy as np

from reply import image, decode, property_cases
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"pushdown"))
# Older experiments also have an entry point called study.py. Load this one by path.
import importlib.util
spec=importlib.util.spec_from_file_location("r86_pushdown",HERE.parent/"pushdown"/"study.py")
pushdown=importlib.util.module_from_spec(spec)
spec.loader.exec_module(pushdown)
from wire import Archive, choose, parse, encode_rows
from routes import previous
from layout import InternPool
BUDGETS,MODES=pushdown.BUDGETS,pushdown.MODES
classify,make,widths=pushdown.classify,pushdown.make,pushdown.widths
read,save,stream=pushdown.read,pushdown.save,pushdown.stream


def one_sided(plan,file,server,meter):
    local,maybe=classify(plan,file)
    if not maybe:
        found=local
    else:
        pred=choose(file,maybe,local)
        packet=pred.packet(file)
        # Server receives only the ordinary request and reconstructs its anchors from SQLite.
        probe,remotepred=parse(packet)
        actual=server.query(probe)
        raw_selected=[(k,v) for k,v in actual if remotepred.admits(int.from_bytes(k,"big"))]
        anchors={}
        returned=[]
        for key,body in actual:
            k=int.from_bytes(key,"big")
            row=previous.unraw(body,widths(plan)[k])
            if remotepred.admits(k):
                returned.append((k,row))
            else:
                anchors[k]=row
        # The receiver derives its own dictionary from local information alone.
        client_anchors={k:row for k,row in local.items() if not pred.admits(k)}
        packets=[image(returned,probe,anchors,mode) for mode in range(5)]
        decoded=[decode(body,widths(plan),file,client_anchors) for body in packets]
        assert all(rows==returned for rows in decoded)
        assert anchors==client_anchors
        best=min(range(5),key=lambda j:(len(packets[j]),j))
        control=min(range(4),key=lambda j:(len(packets[j]),j))
        request_len=len(packet)
        base=request_len+len(encode_rows(raw_selected))
        benefit=len(packets[control])-len(packets[best])
        meter.update(selects=1,request=request_len,plain=base,
                     control=request_len+len(packets[control]),shared=request_len+len(packets[best]),
                     gross_saved=benefit,strict=int(benefit>0),returned=len(returned),
                     excluded=len(anchors),all_sql_rows=len(actual),
                     returned_blob=sum(len(v) for k,v in raw_selected),
                     sql_blob=sum(len(v) for k,v in actual))
        meter["shared_mode_"+str(best if returned else "empty")]+=1
        meter["control_mode_"+str(control if returned else "empty")]+=1
        for mode,body in enumerate(packets):
            meter["fixed_"+str(mode)]+=request_len+len(body)
        found=dict(local)
        found.update(decoded[best])
    for k,row in sorted(found.items()):
        if isinstance(plan,InternPool) or len(row)>4:
            plan.admit(k,row)
    return sorted(found.items())


def replay(records):
    clients={(size,name):make(name,size) for size in BUDGETS for name in MODES}
    meters={key:Counter() for key in clients}
    server=Archive()
    history=[]
    reads=answers=0
    try:
        for i,(words,calls) in enumerate(records):
            row=tuple(words)
            history.append(row)
            server.write(i,row,[])
            for client in clients.values():
                client.write(row)
            for _,file in calls:
                expected=[(k,row) for k,row in enumerate(history) if file in row]
                reads+=1
                answers+=len(expected)
                for key,plan in clients.items():
                    assert one_sided(plan,file,server,meters[key])==expected
        assert server.finish().get("selects",0)==sum(m["selects"] for m in meters.values())
    finally:
        server.db.close()
    return dict(reads=reads,answers=answers,
                by_budget={str(size):{name:dict(meters[size,name]) for name in MODES} for size in BUDGETS})


def aggregate(rows):
    active=[r for r in rows if r["reads"]]
    groups=sorted({r["project"] for r in active})
    ids=[groups.index(r["project"]) for r in active]
    draws=np.random.default_rng(860712).integers(len(groups),size=(10000,len(groups)))
    out={}
    for size in map(str,BUDGETS):
        out[size]={}
        for name in MODES:
            total=Counter()
            for r in rows:
                total.update(r["by_budget"][size][name])
            benefit=np.array([r["by_budget"][size][name].get("gross_saved",0)/r["reads"] for r in active])
            bs=np.bincount(ids,weights=benefit)[draws].sum(axis=1)/np.bincount(ids)[draws].sum(axis=1)
            assert total["control"]-total["shared"]==total["gross_saved"]
            out[size][name]=dict(totals=dict(total),mean_saving=float(benefit.mean()),
                ci95_saving=np.quantile(bs,[.025,.975]).tolist(),win_tasks=int(sum(benefit>0)),
                win_projects=len({r["project"] for r,g in zip(active,benefit) if g>0}))
    return dict(reads=sum(r["reads"] for r in rows),answers=sum(r["answers"] for r in rows),
                sessions=len(rows),tasks=len(active),projects=len(groups),budgets=out)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--collect",action="store_true")
    modes.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    cases=property_cases()
    ledger={}
    for fresh,suffix in ((False,""),(True,"_external")):
        prior=read(HERE.parent/"pushdown"/("task_metrics"+suffix+".json.gz"))
        for panel,sid,task,project,records in stream(fresh):
            key=panel+"/"+sid
            row=replay(records)
            gold=prior[key]
            assert (row["reads"],row["answers"])==(gold["reads"],gold["answers"])
            for size in map(str,BUDGETS):
                for name in MODES:
                    m=row["by_budget"][size][name]
                    old=gold["costs"][size][name]["pushdown"]
                    for a,b in (("plain","wire"),("request","request"),("selects","sql"),
                                ("returned","rows"),("returned_blob","blob")):
                        assert m.get(a,0)==old.get(b,0),(key,a,b)
            ledger[key]=dict(panel=panel,task=task,project=project,**row)
    result={panel:aggregate([r for r in ledger.values() if r["panel"]==panel])
            for panel in sorted({r["panel"] for r in ledger.values()})}
    result["property_roundtrips"]=cases
    save(HERE/"task_metrics.json.gz",ledger,args.verify)
    save(HERE/"results.json",result,args.verify)
    for panel,r in result.items():
        if isinstance(r,dict):
            print(panel,[(size,name,m["totals"].get("control",0),m["totals"].get("shared",0),
                          m["totals"].get("strict",0),m["ci95_saving"])
                         for size,data in r["budgets"].items() for name,m in data.items()])
if __name__=="__main__":
    main()
