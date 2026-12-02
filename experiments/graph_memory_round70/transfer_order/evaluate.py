"""Reconcile masked top-k and bounded-withdrawal guarantees by normalized task on both MiMo panels."""
import argparse
from collections import Counter,defaultdict
from fractions import Fraction
import hashlib
import importlib.util
from itertools import combinations
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/"order"))
from compare import analyze,read,save,R69
spec=importlib.util.spec_from_file_location("r70_resilience_measure",ROOT/"resilience/measure.py")
resilience=importlib.util.module_from_spec(spec)
sys.path.insert(0,str(ROOT/"resilience"))
spec.loader.exec_module(resilience)


def oracle(events,k=3):
    n=len(events)
    latest={}
    support=defaultdict(set)
    for j,(_,fs) in enumerate(events):
        for i,p in enumerate(fs):
            latest[p]=(-j,i)
            support[p].add(j)
    repeated={p for p,js in support.items() if len(js)>1 and n-1 not in js}
    sets={"dynamic":{},"static":{}}
    changed_orders=changed_sets=0
    for count in range(n):
        for removed in combinations(range(n-1),count):
            deleted=set(removed)
            last={}
            scores=Counter()
            for j,(d,files) in enumerate(events):
                if j not in deleted:
                    for i,p in enumerate(files):
                        scores[p]+=Fraction(1,d)
                        last[p]=(-j,i)
            by_type={}
            for name,priority in [("dynamic",last),("static",latest)]:
                row=tuple(sorted(scores,key=lambda p:(-scores[p],*priority[p]))[:k])
                by_type[name]=row
                sets[name][removed]=set(row)
            changed_orders+=by_type["dynamic"]!=by_type["static"]
            changed_sets+=set(by_type["dynamic"])!=set(by_type["static"])
    starting=sets["dynamic"][()]
    counts=Counter(starting_files=len(starting),tie_eligible_windows=bool(repeated),
                   budget_eligible_windows=any(len(support[p]-{n-1})>=2 for p in starting),
                   two_free_windows=n>=3,first_three_order_mask_differences=changed_orders,
                   first_three_set_mask_differences=changed_sets)
    minima={}
    certificates={}
    for name,worlds in sets.items():
        dist={p:min((len(mask) for mask,ids in worlds.items() if p not in ids),default=None) for p in starting}
        minima[name]=dist
        cert_one={p for p in starting if dist[p] is None or dist[p]>1}
        cert_all={p for p in starting if dist[p] is None}
        certificates[name]=(cert_one,cert_all)
        counts[name+"_budget1_guarantees"]=len(cert_one)
        counts[name+"_unlimited_guarantees"]=len(cert_all)
        counts[name+"_budget_gap_files"]=len(cert_one-cert_all)
        counts[name+"_budget_gap_windows"]=int(cert_one!=cert_all)
        assert not cert_one-cert_all or counts["budget_eligible_windows"]
    for i,tag in enumerate(("budget1","unlimited")):
        d,f=certificates["dynamic"][i],certificates["static"][i]
        counts[tag+"_guaranteed_dynamic_only"]=len(d-f)
        counts[tag+"_guaranteed_static_only"]=len(f-d)
        counts[tag+"_semantic_gap_windows"]=int(d!=f)
    counts["any_distance_changed"]=sum(a!=minima["static"][p] for p,a in minima["dynamic"].items())
    counts["windows_any_distance_changed"]=int(bool(counts["any_distance_changed"]))
    assert not changed_orders or repeated
    return counts,minima


def sources():
    specs=[("first",R69/"reachability/mimo.json.gz",ROOT.parents[0]/"graph_memory_round68/transfer_plan/mimo/ledger.json.gz"),
           ("heldout",R69/"reachability/new-mimo.json.gz",R69/"external/ledger.json.gz")]
    for name,bank_file,ledger in specs:
        bank=read(bank_file)
        roster={r[0]:(r[5],r[4]) for r in read(ledger) if r[6]=="selected"}
        assert set(bank)==set(roster) and len({v[0] for v in roster.values()})==len(roster)==len({v[1] for v in roster.values()})
        yield name,bank,roster,dict(bank_sha256=hashlib.sha256(bank_file.read_bytes()).hexdigest(),
                 ledger_sha256=hashlib.sha256(ledger.read_bytes()).hexdigest())


def study(bank,roster):
    groups={"prefix":[],"history_two_free":[]}
    memo={}
    for trace,seq in sorted(bank.items()):
        task=roster[trace][0]
        for right in range(len(seq)):
            for left in range(max(0,right-15),right+1):
                prefix=(left==max(0,right-15))
                history=(right-left>=2)
                if not prefix and not history:
                    continue
                window=seq[left:right+1]
                events=tuple((d,tuple(ps)) for _,d,ps in window)
                if events not in memo:
                    required=1<<(len(window)-1)
                    counters,_=analyze(events,required,3,None)
                    own,dist=oracle(events)
                    assert counters["orders_changed"]==own["first_three_order_mask_differences"]
                    assert counters["sets_changed"]==own["first_three_set_mask_differences"]
                    assert counters["dynamic_guaranteed"]==own["dynamic_unlimited_guarantees"]
                    assert counters["frozen_guaranteed"]==own["static_unlimited_guarantees"]
                    rows,_=resilience.evaluate(events,required,3)
                    assert {r["file"]:r["any"][0] if r["any"] else None for r in rows}==dist["dynamic"]
                    memo[events]={**counters,**own}
                record=dict(trace=trace,task=task,left=left,right=right,
                            source_steps=[t for t,_,_ in window],counts=memo[events])
                if prefix:
                    groups["prefix"].append(record)
                if history:
                    groups["history_two_free"].append(record)
    out={}
    bytask={}
    for scope,records in groups.items():
        summed=Counter()
        tasks=defaultdict(Counter)
        for r in records:
            tasks[r["task"]].update(r["counts"])
            summed.update(r["counts"])
        hit={k:sum(v.get(k,0)>0 for v in tasks.values()) for k in sorted(summed)}
        fractions={}
        for num,den in [("orders_changed","masks"),("sets_changed","masks"),("dynamic_budget_gap_files","starting_files"),
                        ("static_budget_gap_files","starting_files")]:
            vals=[v[num]/v[den] for v in tasks.values() if v[den]]
            fractions[num]=sum(vals)/len(vals) if vals else None
        out[scope]=dict(counts=dict(summed),distinct_tasks=len(tasks),distinct_traces=len({r["trace"] for r in records}),
                        tasks_with_nonzero=hit,equal_task_fractions=fractions)
        bytask[scope]=dict(tasks)
    return out,bytask,groups


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    outcomes={}
    observations={}
    task_counts={}
    ids=[]
    for name,bank,roster,hashes in sources():
        s,t,r=study(bank,roster)
        hashes.update(episodes=len(bank),tasks=len({v[0] for v in roster.values()}),
                     nonempty=sum(map(bool,bank.values())),max_events=max(map(len,bank.values())))
        outcomes[name]=dict(inputs=hashes,**s)
        observations[name]=r
        task_counts[name]=t
        ids.append((set(roster),{v[0] for v in roster.values()},{v[1] for v in roster.values()}))
        print(name,hashes,[(k,v["distinct_tasks"],v["counts"]) for k,v in s.items()])
    overlap=[len(a&b) for a,b in zip(*ids)]
    assert overlap==[0,0,0]
    outcomes["overlap"]=dict(zip(("trace_id","normalized_task","native_session_id"),overlap))
    save(HERE/"results.json",outcomes,args.verify)
    save(HERE/"by_task.json.gz",task_counts,args.verify)
    save(HERE/"windows.json.gz",observations,args.verify)
