"""Evaluate the frozen graph client with unmodified global and pushdown full-row SQL."""

import argparse
from collections import Counter
import gzip
import importlib.util
import json
import random
import sys

import numpy as np

from graph_codec import HERE, InternPool, cold, decode_pool, derive_nodes, graph_image, previous
from layout import base_code

PUSHDOWN = HERE.parent / "pushdown"
sys.path.insert(0,str(PUSHDOWN))
spec = importlib.util.spec_from_file_location("r86_pushdown_study", PUSHDOWN/"study.py")
push = importlib.util.module_from_spec(spec)
spec.loader.exec_module(push)
POLICIES = ("HybridLRU", "GraphLRU")


def fixtures():
    randomizer = random.Random(860605)
    w = tuple(randomizer.sample(range(1 << 52), 30))
    root = w[:18]
    lines = (root, root, root[:5]+w[20:23]+root[-5:],
             tuple(x for j,x in enumerate(root) if j%3 != 1)+w[20:22],
             (0, (1<<52)-1), ((1<<52)-1,))
    keys = [0, 130, 7, 9, 127, 2]
    widths = [1]*131
    for k,line in zip(keys,lines):
        widths[k]=len(line)
    values = list(zip(keys,lines))
    nodes = derive_nodes(values)
    all_kinds = set()
    for words in (None, sorted({x for line in lines for x in line})):
        data = graph_image(nodes, words)
        raw, stats = decode_pool(data,widths)
        assert [(k, previous.unraw(v,widths[k])) for k,v in raw] == values
        all_kinds.update(k for k,_ in stats)
    assert all_kinds == {0,1,2,3}, all_kinds


def observe_image(before, after, widths, originals, base, extra, policy, observe):
    client, stats = cold(policy,after,widths,extra)
    full = client.unpack()
    exact = {k for k,_ in full}
    assert all(previous.unraw(body,widths[k])==originals[k] for k,body in full)
    assert all(s is None if k in exact else s==base[k] for k,s in enumerate(client.sketches))
    observe["states"]+=1
    observe["peak_bytes"]=max(observe["peak_bytes"],len(after))
    observe["max_depth"]=max(observe["max_depth"],max((d for _,d in stats),default=0))
    if after!=before:
        observe["written_state_bytes"]+=len(after)
    if stats:
        observe["graph_states"]+=1
        for kind,depth in stats:
            observe["node_type_"+str(kind)]+=1
            if depth:
                observe["edges"]+=1


def replay(records, extra, reference):
    server=push.Archive()
    states={p:b"" for p in POLICIES}
    observes={p:Counter() for p in POLICIES}
    meters={p:{k:Counter() for k in ("global","pushdown")} for p in POLICIES}
    widths, originals, base=[],[],[]
    reads=answers=0
    try:
        for i,(words,calls) in enumerate(records):
            row=tuple(words)
            server.write(i,row,[])
            originals.append(row)
            base.append(base_code(row))
            for p in POLICIES:
                plan,_=cold(p,states[p],widths,extra)
                plan.write(row)
                after=plan.serialize()
                observe_image(states[p],after,plan.widths,originals,base,extra,p,observes[p])
                states[p]=after
            widths.append(len(row))
            for _,q in calls:
                expected=[(k,w) for k,w in enumerate(originals) if q in w]
                reads+=1
                answers+=len(expected)
                for p in POLICIES:
                    images=[]
                    for mode in ("global","pushdown"):
                        plan,_=cold(p,states[p],widths,extra)
                        got=push.lookup(plan,q,server,mode=="pushdown",meters[p][mode])
                        assert got==expected
                        images.append(plan.serialize())
                    assert images[0]==images[1]
                    observe_image(states[p],images[0],widths,originals,base,extra,p,observes[p])
                    states[p]=images[0]
        assert server.finish().get("selects",0)==sum(m["sql"] for v in meters.values() for m in v.values())
    finally:
        server.db.close()
    assert reads==reference["reads"] and answers==reference["answers"]
    for p,out in meters.items():
        for mode,m in out.items():
            m["wire"]=m["request"]+m["response"]
            assert m["wire"]==14*m["sql"]+12*m["rows"]+m["blob"]+m["extra_request"]
            if p=="HybridLRU":
                for field in ("wire","sql","blob","rows","request","response"):
                    assert m[field]==reference["costs"][str(extra)][p][mode].get(field,0)
        assert out["global"]["sql"]==out["pushdown"]["sql"]
    return dict(reads=reads,answers=answers,states=observes,methods=meters)


def summarize(rows):
    active=[r for r in rows if r["reads"]]
    groups=sorted({r["project"] for r in active})
    ids=[groups.index(r["project"]) for r in active]
    draws=np.random.default_rng(860605).integers(len(groups),size=(10000,len(groups)))
    totals,observed,contrasts={},{},{}
    for p in POLICIES:
        state=Counter()
        for r in rows:
            state.update(r["states"][p])
        for f in ("max_depth","peak_bytes"):
            state[f]=max(r["states"][p].get(f,0) for r in rows)
        observed[p]=state
        totals[p]={}
        for mode in ("global","pushdown"):
            m=Counter()
            for r in rows:
                m.update(r["methods"][p][mode])
            totals[p][mode]=m
    for mode in ("global","pushdown"):
        diff=np.array([(r["methods"]["GraphLRU"][mode]["wire"]-r["methods"]["HybridLRU"][mode]["wire"])
                       /r["reads"] for r in active])
        variation=np.bincount(ids,weights=diff)[draws].sum(axis=1)/np.bincount(ids)[draws].sum(axis=1)
        contrasts[mode]=dict(mean=float(diff.mean()),ci95=np.quantile(variation,[.025,.975]).tolist(),
                             wins=int(sum(diff<0)),ties=int(sum(diff==0)),losses=int(sum(diff>0)))
    return dict(reads=sum(r["reads"] for r in rows),answers=sum(r["answers"] for r in rows),sessions=len(rows),
                active=len(active),projects=len(groups),totals=totals,states=observed,contrasts=contrasts)


def measure(run):
    fixtures()
    new=run==4
    src=push.read(PUSHDOWN/("task_metrics_external.json.gz" if new else "task_metrics.json.gz"))
    ledger={}
    for panel,sid,task,project,records in push.stream(new):
        if panel!=f"Spring{run}":
            continue
        key=panel+"/"+sid
        for extra in (32,128):
            row=replay(records,extra,src[key])
            ledger[f"{extra}/{key}"]=dict(project=project,task=task,extra=extra,**row)
    result={str(extra):summarize([r for r in ledger.values() if r["extra"]==extra]) for extra in (32,128)}
    return ledger,result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",type=int,required=True,choices=(2,3,4))
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    ledger,data=measure(args.run)
    for name,value in (("task_metrics.json.gz",ledger),("results.json",data)):
        file=HERE/(f"run{args.run}_"+name)
        if args.verify:
            assert push.read(file)==value
        else:
            body=(json.dumps(value,indent=None if name.endswith(".gz") else 2,sort_keys=True)+"\n").encode()
            with file.open("xb") as f:
                f.write(gzip.compress(body,mtime=0) if name.endswith(".gz") else body)
    for cap,r in data.items():
        print(args.run,cap,{p:{m:(v.get("sql",0),v["wire"]) for m,v in z.items()} for p,z in r["totals"].items()},
              r["contrasts"],{p:s.get("graph_states",0) for p,s in r["states"].items()},flush=True)


if __name__=="__main__":
    main()
