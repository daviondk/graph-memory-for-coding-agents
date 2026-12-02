"""Cross actual full-record SQLite query plans with three exact client layouts."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

import numpy as np
from wire import Archive, Predicate, choose, exhaustive, parse_rows
from layout import Hybrid, InternPool
from row_storage import CompleteRows, tag_hit
from routes import previous
from replay_hybrid import spring_new

HERE = Path(__file__).resolve().parent
MODES = ("HybridLRU","InternPool","PlusBoth")
BUDGETS = (32,128)


def read(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)


def save(path,data,verify):
    if verify:
        assert read(path)==data,path.name
    else:
        body = (json.dumps(data,sort_keys=True,indent=2 if path.suffix==".json" else None,
                           separators=(",",": "))+"\n").encode()
        with path.open("xb") as file:
            file.write(gzip.compress(body,mtime=0) if path.suffix==".gz" else body)


def make(mode,extra):
    if mode=="HybridLRU":
        plan=Hybrid("LRU")
        plan.extra=plan.cap=extra
        return plan
    if mode=="InternPool":
        return InternPool(extra)
    return CompleteRows("PlusByte",extra)


def widths(plan):
    return plan.widths if isinstance(plan,InternPool) else plan.client.widths


def image(plan):
    if isinstance(plan,Hybrid):
        return plan.serialize()
    if isinstance(plan,InternPool):
        return plan.image
    return (plan.directory,*plan.client.codes)


def classify(plan,q):
    """Return fully recoverable positive rows and unresolved key candidates at this prefix."""
    local={}
    maybe=[]
    if isinstance(plan,InternPool):
        retained=dict(plan.unpack())
        for k,d in enumerate(plan.widths):
            if k in retained:
                row=previous.unraw(retained[k],d)
            elif isinstance(plan,Hybrid):
                sketch=plan.sketches[k]
                if d>4:
                    if tag_hit("PlusByte",sketch,d,q):
                        maybe.append(k)
                    continue
                row=previous.unraw(sketch,d)
            else:
                maybe.append(k)
                continue
            if q in row:
                local[k]=row
    else:
        retained=set(plan.detail())
        for k,d in enumerate(plan.client.widths):
            if d>4 and k not in retained:
                if tag_hit("PlusByte",plan.client.codes[k],d,q):
                    maybe.append(k)
            else:
                row=plan.raw(k)
                if q in row:
                    local[k]=row
    return local,maybe


def lookup(plan,q,server,filtered,m):
    local,maybe=classify(plan,q)
    answer=dict(local)
    if maybe:
        p=choose(q,maybe,local) if filtered else Predicate(0)
        request=p.packet(q)
        response=server.exchange(request)
        remote=parse_rows(response)
        m.update(sql=1,request=len(request),response=len(response),rows=len(remote),
                 blob=sum(len(body) for k,body in remote),extra_request=len(request)-10,
                 duplicates=sum(k in local for k,body in remote))
        m["mode_"+str(p.code)]+=1
        assert all(p.admits(k) for k in maybe)
        for k,body in remote:
            row=previous.unraw(body,widths(plan)[k])
            assert q in row and (k not in local or local[k]==row)
            answer[k]=row
    for k,row in sorted(answer.items()):
        if isinstance(plan,InternPool) or len(row)>4:
            plan.admit(k,row)
    return sorted(answer.items())


def replay(records):
    clients={(size,name,tag):make(name,size) for size in BUDGETS for name in MODES
             for tag in ("global","pushdown")}
    meters={key:Counter() for key in clients}
    server=Archive()
    history=[]
    base=answers=reads=0

    def audit():
        for size in BUDGETS:
            for name in MODES:
                full=image(clients[size,name,"global"])
                assert full==image(clients[size,name,"pushdown"])
                n=len(full) if isinstance(full,bytes) else sum(map(len,full))
                assert n<=base+size
    try:
        for i,(words,calls) in enumerate(records):
            row=tuple(words)
            history.append(row)
            base+=min(26,(52*len(row)+7)//8)
            server.write(i,row,[])
            for client in clients.values():
                client.write(row)
            audit()
            for step,q in calls:
                expected=[(k,w) for k,w in enumerate(history) if q in w]
                reads+=1
                answers+=len(expected)
                for key,client in clients.items():
                    assert lookup(client,q,server,key[2]=="pushdown",meters[key])==expected,(step,key)
                audit()
        physical=server.finish()
        assert physical.get("selects",0)==sum(m["sql"] for m in meters.values())
    finally:
        server.db.close()
    costs={}
    for (size,name,tag),m in meters.items():
        m["wire"]=m["request"]+m["response"]
        assert m["wire"]==14*m["sql"]+12*m["rows"]+m["blob"]+m["extra_request"]
        costs.setdefault(str(size),{}).setdefault(name,{})[tag]=dict(m)
    for size in costs.values():
        for pair in size.values():
            assert pair["pushdown"]["wire"]<=pair["global"]["wire"]
            assert pair["pushdown"].get("sql",0)==pair["global"].get("sql",0)
    return dict(reads=reads,answers=answers,sources=len(history),costs=costs,
                archive={k:physical[k] for k in ("archive_rows","archive_bytes","postings","db_bytes")})


def summary(rows):
    active=[r for r in rows if r["reads"]]
    groups=sorted({r["project"] for r in active})
    ids=[groups.index(r["project"]) for r in active]
    draws=np.random.default_rng(860711).integers(len(groups),size=(10000,len(groups))) if len(groups)>1 else []
    by_budget={}
    for cap in map(str,BUDGETS):
        totals={}
        for name in MODES:
            totals[name]={}
            for tag in ("global","pushdown"):
                counter=Counter()
                for r in rows:
                    counter.update(r["costs"][cap][name][tag])
                totals[name][tag]=dict(counter)
        contrasts={}
        names=[(m,"pushdown",m,"global") for m in MODES]
        names += [("HybridLRU","pushdown",m,"pushdown") for m in ("InternPool","PlusBoth")]
        for a,b,c,d in names:
            diff=np.array([(r["costs"][cap][a][b]["wire"]-r["costs"][cap][c][d]["wire"])/r["reads"]
                           for r in active])
            effect={"mean":float(diff.mean()) if len(diff) else None,"wins":int(sum(diff<0)),
                    "ties":int(sum(diff==0)),"losses":int(sum(diff>0))}
            if len(groups)>1:
                bs=np.bincount(ids,weights=diff)[draws].sum(axis=1)/np.bincount(ids)[draws].sum(axis=1)
                effect["ci95"]=np.quantile(bs,[.025,.975]).tolist()
            contrasts["/".join((a,b,c,d))]=effect
        by_budget[cap]=dict(totals=totals,contrasts=contrasts)
    return dict(reads=sum(r["reads"] for r in rows),answers=sum(r["answers"] for r in rows),
                sessions=len(rows),active=len(active),projects=len(groups),budgets=by_budget)


def stream(new):
    if not new:
        for panel,sid,task,project,eligible,records in spring_new():
            if eligible:
                yield panel,sid,task,project,records
        return
    path=HERE.parent/"external"
    catalog=read(path/"catalog.json.gz")["selected"]
    for sid,records in sorted(read(path/"inputs.json.gz").items()):
        entry=catalog[sid]
        assert not entry["prior_project"]
        yield "Spring"+str(entry["run"]),sid,entry["task"],entry["project"],records


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    parser.add_argument("--external",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    cases=exhaustive()
    existing=None if args.external else read(HERE.parent/"budget/task_metrics.json.gz")
    ledger={}
    for panel,sid,task,project,records in stream(args.external):
        key=panel+"/"+sid
        row=replay(records)
        if existing is not None:
            old=existing[key]
            assert (old["reads"],old["answers"])==(row["reads"],row["answers"])
            for cap in map(str,BUDGETS):
                for name in MODES:
                    assert old["budgets"][cap][name]["sql"]==row["costs"][cap][name]["global"].get("sql",0)
        ledger[key]=dict(panel=panel,task=task,project=project,**row)
    result={panel:summary([r for r in ledger.values() if r["panel"]==panel])
            for panel in sorted({r["panel"] for r in ledger.values()})}
    result["exhaustive_cases"]=cases
    suffix="_external" if args.external else ""
    save(HERE/("task_metrics"+suffix+".json.gz"),ledger,args.verify)
    save(HERE/("results"+suffix+".json"),result,args.verify)
    for panel,z in result.items():
        if isinstance(z,dict):
            print(panel,z["reads"],{cap:{name:(pairs["global"]["wire"],pairs["pushdown"]["wire"])
            for name,pairs in cell["totals"].items()} for cap,cell in z["budgets"].items()})
    print("Verified",cases,"counterfactual query costs")
if __name__=="__main__":
    main()
