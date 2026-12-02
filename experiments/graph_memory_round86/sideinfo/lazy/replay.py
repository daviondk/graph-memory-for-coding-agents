"""Cross-check lazy encoder decisions against every native eager packet and SQL receipt."""

import argparse
from collections import Counter
import gzip
import json
import random

import numpy as np

from physical import HERE, PLANS, MeasuredDB, image, mode4_size, one, side
from wire import Predicate, choose


def property_test():
    rnd=random.Random(860607)
    n=0
    exercised=Counter()
    for trial in range(72):
        q=2**52-1
        db=MeasuredDB()
        universe=list(range([1,3,7,15,31,63,127,255][trial%8]+1))
        lines=[]
        try:
            for k in range(10):
                if trial%4==0:
                    pool=universe if k%2 else [w+512 for w in universe]
                else:
                    pool=universe
                count=rnd.randint(0,min(20,len(pool)))
                words=rnd.sample(pool,count)
                words.insert(rnd.randrange(count+1),q)
                line=tuple(words)
                lines.append(line)
                db.archive.write(k,line,[])
            for keep in ((),tuple(range(10)),tuple(range(0,10,2)),tuple(range(2,10))):
                request=Predicate(1,keep).packet(q)
                reference,packets,anchors=one(db,request,"Full",Counter())
                kept=[(k,w) for k,w in enumerate(lines) if k in keep]
                external={w for _,line in kept for w in line if w!=q}
                vocabulary={w for line in anchors.values() for w in line if w!=q}
                overlap=external&vocabulary
                assert mode4_size(kept,q,overlap,len(overlap))<=len(packets[4])
                assert mode4_size(kept,q,overlap,len(vocabulary))==len(packets[4])
                for method in PLANS[1:]:
                    result,basic,_=one(db,request,method,exercised)
                    forced,_,_=one(db,request,method,Counter(),force_four=True)
                    assert result==reference and basic==packets[:4] and forced==packets[4]
                n+=1
        finally:
            db.db.close()
    assert exercised["early_disjoint"] and exercised["early_lower_bound"] and exercised["strict"]
    return n


def one_event(plan,file,server,meters,vm,history):
    local,maybe=side.classify(plan,file)
    if not maybe:
        found=local
    else:
        pred=choose(file,maybe,local)
        request=pred.packet(file)
        local_anchors={k:row for k,row in local.items() if not pred.admits(k)}
        expected=[(k,line) for k,line in enumerate(history) if file in line and pred.admits(k)]
        chosen,packets,remote_anchors=one(server,request,"Full",meters["Full"],vm)
        assert remote_anchors==local_anchors
        assert all(side.decode(body,side.widths(plan),file,local_anchors)==expected for body in packets)
        assert chosen==min(enumerate(packets),key=lambda p:(len(p[1]),p[0]))[1]
        for method in PLANS:
            m=meters[method]
            if method!="Full":
                result,basic,_=one(server,request,method,m,vm)
                assert result==chosen and basic==packets[:4]
            m["reads_remote"]+=1
            m["request"]+=len(request)
            m["reply"]+=len(chosen)
            m["selected_four"]+=len(chosen)>4 and chosen[4]==4
        forced,basic,_=one(server,request,"Length",Counter(),force_four=True)
        assert forced==packets[4] and basic==packets[:4]
        found=dict(local)
        found.update(side.decode(chosen,side.widths(plan),file,local_anchors))
    for k,line in sorted(found.items()):
        if isinstance(plan,side.InternPool) or len(line)>4:
            plan.admit(k,line)
    return sorted(found.items())


def measure_task(records,run,reference):
    clients={(size,name):side.make(name,size) for size in side.BUDGETS for name in side.MODES}
    meters={key:{m:Counter() for m in PLANS} for key in clients}
    server=MeasuredDB()
    history=[]
    reads=answers=0
    try:
        for i,(words,calls) in enumerate(records):
            row=tuple(words)
            history.append(row)
            server.archive.write(i,row,[])
            for plan in clients.values():
                plan.write(row)
            for _,file in calls:
                expected=[(k,w) for k,w in enumerate(history) if file in w]
                reads+=1
                answers+=len(expected)
                for (size,name),plan in clients.items():
                    vm=run==4 and size==32 and name=="InternPool"
                    assert one_event(plan,file,server,meters[size,name],vm,history)==expected
    finally:
        server.db.close()
    by={}
    for (size,name),cell in meters.items():
        out=reference["by_budget"][str(size)][name]
        for tag,m in cell.items():
            assert m["returned_blob"]==out.get("returned_blob",0)
            assert m["request"]+m["reply"]==out.get("shared",0)
            assert m["reads_remote"]==out.get("selects",0)
            assert m["selected_four"]==out.get("strict",0)
            assert m["blob"]==m["returned_blob"]+m["anchor_blob"]
            if tag=="Full":
                assert m["sql"]==m["reads_remote"] and m["blob"]==out.get("sql_blob",0)
            elif tag=="Length":
                assert m["materialized"]==m["selected_four"]==m["strict"]
        assert cell["Length"]["blob"]<=cell["Probe"]["blob"]<=cell["Lazy"]["blob"]<=cell["Full"]["blob"]
        by.setdefault(str(size),{})[name]=cell
    assert (reads,answers)==(reference["reads"],reference["answers"])
    return dict(reads=reads,answers=answers,by_budget=by),server.explain


def summarize(rows):
    active=[r for r in rows if r["reads"]]
    groups=sorted({r["project"] for r in active})
    ids=[groups.index(r["project"]) for r in active]
    draws=np.random.default_rng(860607).integers(len(groups),size=(10000,len(groups)))
    cells={}
    for size in map(str,side.BUDGETS):
        for name in side.MODES:
            totals,contrasts={},{}
            for plan in PLANS:
                m=Counter()
                for r in rows:
                    m.update(r["by_budget"][size][name][plan])
                totals[plan]=m
                if plan!="Full":
                    dif=np.array([(r["by_budget"][size][name]["Full"].get("blob",0)-
                                   r["by_budget"][size][name][plan].get("blob",0))/r["reads"] for r in active])
                    bs=np.bincount(ids,weights=dif)[draws].sum(axis=1)/np.bincount(ids)[draws].sum(axis=1)
                    contrasts[plan]=dict(saving=float(dif.mean()),ci95=np.quantile(bs,[.025,.975]).tolist(),
                                         wins=int(sum(dif>0)),ties=int(sum(dif==0)))
            cells.setdefault(size,{})[name]=dict(totals=totals,contrasts=contrasts)
    return dict(sessions=len(rows),active=len(active),projects=len(groups),reads=sum(r["reads"] for r in rows),
                answers=sum(r["answers"] for r in rows),budgets=cells)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",type=int,required=True,choices=(2,3,4))
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    cases=property_test()
    ref=side.read(HERE.parent/"task_metrics.json.gz")
    ledger={}
    explain={}
    for panel,sid,task,project,records in side.stream(args.run==4):
        if panel!=f"Spring{args.run}":
            continue
        key=panel+"/"+sid
        row,plans=measure_task(records,args.run,ref[key])
        ledger[key]=dict(task=task,project=project,**row)
        for tag,plan in plans.items():
            if plan not in explain.setdefault(tag,[]):
                explain[tag].append(plan)
    result=summarize(list(ledger.values()))
    result["sql_plans"]=explain
    result["synthetic_requests"]=cases
    for name,value in (("task_metrics.json.gz",ledger),("results.json",result)):
        path=HERE/(f"run{args.run}_"+name)
        if args.verify:
            assert side.read(path)==value
        else:
            body=(json.dumps(value,indent=None if name.endswith(".gz") else 2,sort_keys=True)+"\n").encode()
            with path.open("xb") as f:
                f.write(gzip.compress(body,mtime=0) if name.endswith(".gz") else body)
    cell=result["budgets"]["32"]["InternPool"]
    print(args.run, {p:{f:m.get(f,0) for f in ("blob","sql","returned_blob","materialized","selected_four","vm_steps")}
                     for p,m in cell["totals"].items()},cell["contrasts"])


if __name__=="__main__":
    main()
