"""Cross the registered ordinary predicate controls at identical client states."""
import argparse
from collections import Counter
import importlib.util
from pathlib import Path
import sys
import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
spec=importlib.util.spec_from_file_location("pushdown_core",HERE.parent/"study.py")
core=importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
from wire import Archive, Predicate, choices, choose, parse_rows
from layout import InternPool
from routes import previous


def replay(records):
    clients={(size,name):core.make(name,size) for size in core.BUDGETS for name in core.MODES}
    counts={key:Counter() for key in clients}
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
                expected={k:v for k,v in enumerate(history) if file in v}
                reads+=1
                answers+=len(expected)
                for key,client in clients.items():
                    known,maybe=core.classify(client,file)
                    found=dict(known)
                    if maybe:
                        options=choices(maybe,known)
                        def shortest(a,b):
                            return min((options[a],options[b]),key=lambda p:(len(p.packet(file)),p.code))
                        plans={"SkipKnown":shortest(2,4) if known else options[0],
                               "OnlyUnknown":shortest(1,3) if known else options[0],
                               "Choice":choose(file,maybe,known)}
                        for name,plan in plans.items():
                            found=dict(known)
                            packet=plan.packet(file)
                            response=server.exchange(packet)
                            counts[key][name]+=len(packet)+len(response)
                            counts[key]["queries"]+=1
                            for k,raw in parse_rows(response):
                                found[k]=previous.unraw(raw,core.widths(client)[k])
                            assert found==expected
                    assert found==expected
                    for k,v in sorted(found.items()):
                        if isinstance(client,InternPool) or len(v)>4:
                            client.admit(k,v)
        assert server.finish().get("selects",0)==sum(m["queries"] for m in counts.values())
    finally:
        server.db.close()
    return dict(reads=reads,answers=answers,
        by_budget={str(size):{name:dict(counts[size,name]) for name in core.MODES} for size in core.BUDGETS})


def summarize(rows):
    active=[r for r in rows if r["reads"]]
    groups=sorted({r["project"] for r in active})
    ids=[groups.index(r["project"]) for r in active]
    draws=np.random.default_rng(860713).integers(len(groups),size=(10000,len(groups)))
    out={}
    for size in map(str,core.BUDGETS):
        out[size]={}
        for name in core.MODES:
            total=sum((Counter(r["by_budget"][size][name]) for r in rows),Counter())
            contrasts={}
            for arm in ("SkipKnown","OnlyUnknown"):
                saving=np.array([(r["by_budget"][size][name].get(arm,0)-r["by_budget"][size][name].get("Choice",0))/r["reads"] for r in active])
                assert (saving>=0).all()
                b=np.bincount(ids,weights=saving)[draws].sum(axis=1)/np.bincount(ids)[draws].sum(axis=1)
                contrasts[arm]=dict(mean_saving=float(saving.mean()),ci95=np.quantile(b,[.025,.975]).tolist(),positive=int(sum(saving>0)))
            out[size][name]=dict(totals=dict(total),contrasts=contrasts)
    return dict(tasks=len(active),projects=len(groups),budgets=out)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("checks require Python without -O")
    ledger={}
    for ext,suffix in ((False,""),(True,"_external")):
        old=core.read(HERE.parent/("task_metrics"+suffix+".json.gz"))
        for panel,sid,task,project,records in core.stream(ext):
            key=panel+"/"+sid
            row=replay(records)
            for size,v in row["by_budget"].items():
                for name,counts in v.items():
                    prev=old[key]["costs"][size][name]["pushdown"]
                    assert counts.get("Choice",0)==prev["wire"] and counts.get("queries",0)==3*prev.get("sql",0)
            ledger[key]=dict(panel=panel,task=task,project=project,**row)
    result={panel:summarize([r for r in ledger.values() if r["panel"]==panel])
        for panel in sorted({r["panel"] for r in ledger.values()})}
    core.save(HERE/"task_metrics.json.gz",ledger,args.verify)
    core.save(HERE/"results.json",result,args.verify)
    for k,data in result.items():
        print(k,data["budgets"]["32"]["InternPool"])
if __name__=="__main__":
    main()
