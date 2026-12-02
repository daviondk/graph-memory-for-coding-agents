"""Replay and cold-restore exact agent-memory aliases against the registered controls."""

import argparse
from collections import Counter
import gzip
import json

import numpy as np

from alias import Aliases, EDGES, HERE, base, edges, header, previous, push, unpack_header
from layout import base_code

ALIASES=("AliasLRU","AliasGraph")
BASES={"AliasLRU":"HybridLRU","AliasGraph":"GraphLRU"}


def audit(plan, history, size):
    assert plan.widths==list(map(len,history))
    for k,target in plan.aliases.items():
        assert target<k and target not in plan.aliases and history[k]==history[target]
    full=dict(plan.inner.unpack())
    for i,k in enumerate(plan.keys):
        if i in full:
            assert previous.unraw(full[i],len(history[k]))==history[k] and plan.inner.sketches[i] is None
        else:
            assert plan.inner.sketches[i]==base_code(history[k])
    assert len(plan.image())<=size+sum(base(len(w)) for w in history)


def synthetic():
    # Multi-byte alias gap, many repeated positions and a distant parent pointer.
    m={128:0,130:1}
    h=header(m)
    assert unpack_header(h+b"tail",[5]*131)==(m,len(h))
    server=push.Archive()
    parent=(0, (1<<52)-1, 23, 55, 123)
    events=[parent,parent,tuple(reversed(parent))]
    events.extend(tuple(range(1000+j*20,1018+j*20)) for j in range(13))
    seen_missing=False
    try:
        p=Aliases("AliasGraph",32)
        hist=[]
        for i,row in enumerate(events):
            server.write(i,row,[])
            p=Aliases("AliasGraph",32,p.image(),tuple(map(len,hist)))
            p.write(row)
            hist.append(row)
            audit(p,hist,32)
            if i>=1:
                assert p.aliases[1]==0
            if i>=2:
                assert 2 not in p.aliases
            if 1 in p.aliases and 0 not in dict(p.inner.unpack()):
                seen_missing=True
        assert seen_missing, "fixture must evict the canonical wide source while the alias is live"
        answers=[(k,w) for k,w in enumerate(hist) if 0 in w]
        for filtered in (False,True):
            restored=Aliases("AliasGraph",32,p.image(),tuple(map(len,hist)))
            assert restored.read(0,server,filtered,Counter())==answers
    finally:
        server.db.close()


def replay(records, extra, reference):
    server=push.Archive()
    states={p:b"" for p in ALIASES}
    meters={p:{m:Counter() for m in ("global","pushdown")} for p in ALIASES}
    usage={p:Counter() for p in ALIASES}
    history=[]
    widths=[]
    reads=answers=0

    def audit_image(policy,new):
        plan=Aliases(policy,extra,new,list(map(len,history)))
        audit(plan,history,extra)
        v=usage[policy]
        v["states"]+=1
        v["states_with_alias"]+=bool(plan.aliases)
        v["peak_bytes"]=max(v["peak_bytes"],len(new))
        v["peak_header"]=max(v["peak_header"],len(header(plan.aliases)))
        if new!=states[policy]:
            v["written_state_bytes"]+=len(new)
        v["final_aliases"]=len(plan.aliases)
        v["final_header"]=len(header(plan.aliases))
        full=set(dict(plan.inner.unpack()))
        temp={k:i for i,k in enumerate(plan.keys)}
        v["states_referencing_evicted_wide"]+=any(temp[parent] not in full and plan.widths[parent]>4
                                                   for parent in plan.aliases.values())
        states[policy]=new

    try:
        for i,(words,calls) in enumerate(records):
            row=tuple(words)
            server.write(i,row,[])
            history.append(row)
            for p in ALIASES:
                policy=Aliases(p,extra,states[p],widths)
                policy.write(row)
                audit_image(p,policy.image())
            widths.append(len(row))
            for _,q in calls:
                expected=[(k,w) for k,w in enumerate(history) if q in w]
                reads+=1
                answers+=len(expected)
                for p in ALIASES:
                    after=[]
                    for mode in ("global","pushdown"):
                        policy=Aliases(p,extra,states[p],widths)
                        assert policy.read(q,server,mode=="pushdown",meters[p][mode])==expected
                        after.append(policy.image())
                    assert after[0]==after[1]
                    audit_image(p,after[0])
        assert server.finish().get("selects",0)==sum(m["sql"] for z in meters.values() for m in z.values())
    finally:
        server.db.close()
    assert reads==reference["reads"] and answers==reference["answers"]
    for p,out in meters.items():
        for mode,m in out.items():
            m["wire"]=m["request"]+m["response"]
            assert m["wire"]==14*m["sql"]+12*m["rows"]+m["blob"]+m["extra_request"]
            if usage[p]["final_aliases"]==0:
                for k in ("sql","rows","wire","blob"):
                    assert m[k]==reference["methods"][BASES[p]][mode].get(k,0)
        assert out["global"]["sql"]==out["pushdown"]["sql"]
    meters.update(reference["methods"])
    return dict(reads=reads,answers=answers,states=usage,methods=meters)


def summarise(rows):
    active=[r for r in rows if r["reads"]]
    groups=sorted({r["project"] for r in active})
    ids=[groups.index(r["project"]) for r in active]
    draws=np.random.default_rng(860606).integers(len(groups),size=(10000,len(groups)))
    totals,observed,contrasts={},{},{}
    for p in (*ALIASES,"HybridLRU","GraphLRU"):
        if p in ALIASES:
            state=Counter()
            for r in rows:
                state.update(r["states"][p])
            for f in ("peak_header","peak_bytes"):
                state[f]=max(r["states"][p].get(f,0) for r in rows)
            state["sessions_with_alias"]=sum(r["states"][p].get("final_aliases",0)>0 for r in rows)
            observed[p]=state
        totals[p]={}
        for mode in ("global","pushdown"):
            m=Counter()
            for r in rows:
                m.update(r["methods"][p][mode])
            totals[p][mode]=m
    for a,b in (("AliasGraph","GraphLRU"),("AliasLRU","HybridLRU"),("AliasGraph","AliasLRU")):
        contrasts[a+"-"+b]={}
        for mode in ("global","pushdown"):
            diff=np.array([(r["methods"][a][mode]["wire"]-r["methods"][b][mode]["wire"])
                           /r["reads"] for r in active])
            variation=np.bincount(ids,weights=diff)[draws].sum(axis=1)/np.bincount(ids)[draws].sum(axis=1)
            contrasts[a+"-"+b][mode]=dict(mean=float(diff.mean()),ci95=np.quantile(variation,[.025,.975]).tolist(),
                                         wins=int(sum(diff<0)),ties=int(sum(diff==0)),losses=int(sum(diff>0)))
    return dict(sessions=len(rows), active=len(active),projects=len(groups),reads=sum(r["reads"] for r in rows),
                answers=sum(r["answers"] for r in rows),totals=totals,states=observed,contrasts=contrasts)


def measure(run):
    synthetic()
    ref=push.read(EDGES/f"run{run}_task_metrics.json.gz")
    ledger={}
    for panel,sid,task,project,records in push.stream(run==4):
        if panel!=f"Spring{run}":
            continue
        for extra in (32,128):
            key=f"{extra}/{panel}/{sid}"
            row=replay(records,extra,ref[key])
            ledger[key]=dict(task=task,project=project,extra=extra,**row)
    result={str(extra):summarise([r for r in ledger.values() if r["extra"]==extra]) for extra in (32,128)}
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
    ledger,result=measure(args.run)
    for name,val in (("task_metrics.json.gz",ledger),("results.json",result)):
        path=HERE/(f"run{args.run}_"+name)
        if args.verify:
            assert push.read(path)==val
        else:
            body=(json.dumps(val,indent=None if name.endswith(".gz") else 2,sort_keys=True)+"\n").encode()
            with path.open("xb") as f:
                f.write(gzip.compress(body,mtime=0) if name.endswith(".gz") else body)
    for cap,r in result.items():
        print(args.run,cap,{p:{m:(v.get("sql",0),v["wire"]) for m,v in z.items()} for p,z in r["totals"].items()},
              r["contrasts"]["AliasGraph-GraphLRU"],flush=True)


if __name__=="__main__":
    main()
