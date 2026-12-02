"""Compare completed tool blocks with synchronous DB lookups at native Read starts."""

import argparse
from bisect import bisect_left
from collections import Counter
import gzip
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys

import numpy as np

HERE=Path(__file__).resolve().parent
R86=HERE.parent
CLOCKS=R86/"adaptive_read"/"correction"
sys.path.insert(0,str(R86/"pushdown"))
spec=importlib.util.spec_from_file_location("r86_storage_push",R86/"pushdown"/"study.py")
push=importlib.util.module_from_spec(spec)
spec.loader.exec_module(push)

GROUPS=("accepted_after","accepted_before","accepted_all","all_addressable","rejected_addressable",
        "old_common","added_after")
CONDITIONS=("online","accepted_only")
CELLS=[(n,p,t) for n in push.BUDGETS for p in push.MODES for t in ("global","pushdown")]
FIELDS=("sql","rows","blob","request","response","wire")


def gz(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def audit_client(clients,base):
    for size in push.BUDGETS:
        for p in push.MODES:
            a=push.image(clients[size,p,"global"])
            b=push.image(clients[size,p,"pushdown"])
            assert a==b
            assert (len(a) if isinstance(a,bytes) else sum(map(len,a)))<=base+size


def record_counts(records):
    old={}
    for i,(_,calls) in enumerate(records):
        for start,q in calls:
            assert start not in old
            old[start]=(i+1,q)
    return old


def cohort(records,searches,opens,rejected,old):
    times=[t for t,_ in searches]
    assert times==sorted(set(times))
    assert [w for _,w in searches]==[w for w,_ in records]
    assert len({s for s,e,q in opens})==len(opens)
    assert all(s<e for s,e,q in opens)
    rows=[tuple(w) for _,w in searches]
    lookup={s:(e,q) for s,e,q in opens}
    assert all(lookup[s][1]==q for s,(_,q) in old.items())
    peers=Counter(sources=len(searches),accepted=len(opens),old=len(old),other=len(rejected))
    all_events=set(times)
    for s,e,q in opens:
        assert s not in all_events
        all_events.add(s)
        new_n=bisect_left(times,s)
        if new_n:
            peers["accepted_after"]+=1
        else:
            peers["accepted_before"]+=1
        if s in old:
            old_n,q_old=old[s]
            assert q_old==q
            if new_n==old_n:
                peers["same_prefix"]+=1
            elif new_n>old_n:
                peers["strict_more_sources"]+=1
            else:
                peers["strict_fewer_sources"]+=1
            old_hits=[k for k in range(old_n) if q in rows[k]]
            new_hits=[k for k in range(new_n) if q in rows[k]]
            peers["common_changed_answer"]+=old_hits!=new_hits
            peers["common_hits_added"]+=len(set(new_hits)-set(old_hits))
            peers["common_hits_lost"]+=len(set(old_hits)-set(new_hits))
            peers["old_answer_occurrences"]+=len(old_hits)
        elif new_n:
            peers["added_after"]+=1
        else:
            peers["added_before"]+=1
        peers["strict_answer_occurrences"]+=sum(q in z for z in rows[:new_n])
    for s,e,status,q in rejected:
        assert s not in all_events and (e is None or s<e)
        all_events.add(s)
        peers["other_"+status]+=1
        peers["other_with_address"]+=q is not None
        peers["other_without_address"]+=q is None
    return peers


def frozen_series(records, reference):
    replayed=push.replay(records)
    for size in map(str,push.BUDGETS):
        for p in push.MODES:
            for mode in ("global","pushdown"):
                assert replayed["costs"][size][p][mode]==reference["costs"][size][p][mode]
    for key in ("reads","answers","sources","archive"):
        assert replayed[key]==reference[key]
    return {"counts":dict(reads=replayed["reads"],answers=replayed["answers"]),
            "cells":{f"{n}/{p}/{t}":{f:replayed["costs"][str(n)][p][t].get(f,0) for f in FIELDS}
                     for n,p,t in CELLS}}


def strict_series(searches, opens, rejected, old, all_starts):
    events=[(t,"complete",k,row) for k,(t,row) in enumerate(searches)]
    events.extend((s,"accepted",0,q) for s,e,q in opens)
    if all_starts:
        events.extend((s,"other",0,q) for s,e,status,q in rejected if q is not None)
    events.sort()
    assert len({e[0] for e in events})==len(events)
    clients={k:push.make(k[1],k[0]) for k in CELLS}
    group={g:dict(counts=Counter(),cells={}) for g in GROUPS}
    server=push.Archive()
    base=selects=0
    history=[]
    try:
        for tick,action,count,payload in events:
            if action=="complete":
                assert count==len(history)
                words=tuple(payload)
                history.append(words)
                base+=min(26,(52*len(words)+7)//8)
                server.write(count,words,[])
                for plan in clients.values():
                    plan.write(words)
                audit_client(clients,base)
                continue
            q=payload
            expected=[(k,w) for k,w in enumerate(history) if q in w]
            independent=[(k,tuple(w)) for k,(end,w) in enumerate(searches) if end<tick and q in w]
            assert expected==independent
            tags=["all_addressable"]
            if action=="accepted":
                tags.extend(["accepted_all", "accepted_after" if history else "accepted_before"])
                if tick in old:
                    tags.append("old_common")
                elif history:
                    tags.append("added_after")
            else:
                tags.append("rejected_addressable")
            for g in tags:
                group[g]["counts"].update(reads=1,answers=len(expected))
            for (size,policy,mode),plan in clients.items():
                m=Counter()
                assert push.lookup(plan,q,server,mode=="pushdown",m)==expected
                m["wire"]=m["request"]+m["response"]
                if not history:
                    assert m["sql"]==m["wire"]==0 and not expected
                selects+=m["sql"]
                key=f"{size}/{policy}/{mode}"
                data={f:m[f] for f in FIELDS}
                for g in tags:
                    group[g]["cells"].setdefault(key,Counter()).update(data)
            audit_client(clients,base)
        assert server.finish().get("selects",0)==selects
        for g,rc in group.items():
            for n,p,t in CELLS:
                rc["cells"].setdefault(f"{n}/{p}/{t}",{})
            for n in push.BUDGETS:
                for p in push.MODES:
                    a,b=[rc["cells"][f"{n}/{p}/{m}"] for m in ("global","pushdown")]
                    assert a.get("wire",0)>=b.get("wire",0) and a.get("sql",0)==b.get("sql",0)
    finally:
        server.db.close()
    return group


def stats(group):
    active=[(p,r) for p,r in group if r["counts"].get("reads",0)]
    counts=Counter()
    for _,r in group:
        counts.update(r["counts"])
    totals={}
    contrasts={}
    for n,p,t in CELLS:
        key=f"{n}/{p}/{t}"
        m=Counter()
        for _,v in group:
            m.update(v["cells"][key])
        totals[key]=dict(m)
    if active:
        groups=sorted({p for p,_ in active})
        ids=[groups.index(p) for p,_ in active]
        draw=np.random.default_rng(860608).integers(len(groups),size=(10000,len(groups)))
        comps=[(n,p,"pushdown",p,"global") for n in push.BUDGETS for p in push.MODES]
        comps.extend((n,"HybridLRU",t,p,t) for n in push.BUDGETS for p in ("InternPool","PlusBoth")
                     for t in ("global","pushdown"))
        for n,a,m,b,o in comps:
            x,y=f"{n}/{a}/{m}",f"{n}/{b}/{o}"
            d=np.array([(z["cells"][x].get("wire",0)-z["cells"][y].get("wire",0))/z["counts"]["reads"]
                        for _,z in active])
            bs=np.bincount(ids,weights=d)[draw].sum(axis=1)/np.bincount(ids)[draw].sum(axis=1)
            contrasts[x+" - "+y]=dict(mean=float(d.mean()),ci95=np.quantile(bs,[.025,.975]).tolist(),
                                       wins=int(sum(d<0)),ties=int(sum(d==0)),losses=int(sum(d>0)))
    else:
        groups=[]
    return dict(counts=counts,sessions=len(group),active=len(active),projects=len(groups),totals=totals,contrasts=contrasts)


def measure():
    bank=gz(R86/"external"/"inputs.json.gz")
    roster=gz(R86/"external"/"catalog.json.gz")["selected"]
    ledger=gz(R86/"external"/"ledger.json.gz")
    clocks=gz(CLOCKS/"native.json.gz")
    other=gz(CLOCKS/"other_starts.json.gz")
    failed=gz(CLOCKS/"failed_start_ids.json.gz")
    baseline=gz(R86/"pushdown"/"task_metrics_external.json.gz")
    tasks={}
    assert len(bank)==99 and set(bank)==set(ledger)==set(roster) and set(failed)==set(bank)
    for sid,records in sorted(bank.items()):
        meta=roster[sid]
        assert meta["run"]==4 and not meta["prior_project"] and ledger[sid]["status"]=="included"
        searches,opens=clocks[sid]
        rejected=failed[sid]
        assert sorted((s,e) for s,e,stat,q in rejected)==sorted(tuple(row) for row in other[sid])
        assert len(opens)==ledger[sid]["counts"].get("read_accepted",0)
        assert len(opens)+len(rejected)==ledger[sid]["counts"].get("read_starts",0)
        old=record_counts(records)
        pop=cohort(records,searches,opens,rejected,old)
        assert len(old)==ledger[sid]["counts"].get("eligible_reads",0)
        assert pop["accepted"]-pop["old"]==ledger[sid]["counts"].get("before_first",0)
        key="Spring4/"+sid
        old_result=frozen_series(records,baseline[key])
        online=strict_series(searches,opens,rejected,old,True)
        conditional=(strict_series(searches,opens,rejected,old,False) if any(q is not None for s,e,stat,q in rejected)
                     else online)
        assert pop["strict_answer_occurrences"]==online["accepted_all"]["counts"]["answers"]
        assert pop["old_answer_occurrences"]==old_result["counts"]["answers"]
        tasks[key]=dict(task=meta["task"],project=meta["project"],sha256=ledger[sid]["trajectory_sha256"],
                        cohort=pop,block=old_result,online=online,accepted_only=conditional)
    summary={}
    count=Counter()
    for r in tasks.values():
        count.update(r["cohort"])
    summary["cohort"]=count
    summary["block"]=stats([(r["project"],r["block"]) for r in tasks.values()])
    for name in CONDITIONS:
        summary[name]={g:stats([(r["project"],r[name][g]) for r in tasks.values()]) for g in GROUPS}
    files=[R86/"external"/f for f in ("catalog.json.gz","ledger.json.gz","inputs.json.gz")]
    files.extend(CLOCKS/n for n in ("acquire_clocks.py","failed_ids.py","native.json.gz","other_starts.json.gz","failed_start_ids.json.gz"))
    summary["sha256_inputs"]={p.relative_to(R86).as_posix():digest(p) for p in files}
    return tasks,summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    tasks,summary=measure()
    for name,val in (("task_metrics.json.gz",tasks),("results.json.gz",summary)):
        path=HERE/name
        if args.verify:
            assert gz(path)==val
        else:
            body=(json.dumps(val,sort_keys=True,separators=(",",":"))+"\n").encode()
            with path.open("xb") as f:
                f.write(gzip.compress(body,mtime=0))
    print("Cohort",dict(summary["cohort"]))
    for label,v in (("blocks",summary["block"]),("strict",summary["online"]["accepted_after"]),
                    ("successful only",summary["accepted_only"]["accepted_after"])):
        print(label,v["counts"],{k:z.get("wire",0) for k,z in v["totals"].items() if k.startswith("32/")},
              v["contrasts"].get("32/HybridLRU/pushdown - 32/InternPool/pushdown"))


if __name__=="__main__":
    main()
