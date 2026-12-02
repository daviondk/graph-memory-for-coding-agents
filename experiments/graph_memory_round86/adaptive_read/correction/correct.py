"""Compare block, receipt-gated and native-time forecasts on identical authored sessions."""
import argparse
from bisect import bisect_left
from collections import Counter
import gzip
import json
from pathlib import Path
import sys
import numpy as np

HERE=Path(__file__).resolve().parent
R86=HERE.parents[1]
DEMAND=R86/"demand"
CONF=DEMAND/"confirmation"
sys.path.insert(0,str(CONF))
import confirm
demand=confirm.study
LAYERS=("projected","receipt_gated","native")
ARMS=demand.METHODS


def cohorts():
    for sid,meta,counts,prior,sources in demand.read_inputs():
        yield "Spring"+str(meta["run"]),sid,meta["task"],meta["project"],sources
    for panel,sid,meta,sources in confirm.sources():
        yield panel,sid,meta["task"],meta["project"],sources


def add_forecast(m,arms,known,q):
    m["forecasts"]+=1
    if q is None:
        return
    m["targets"]+=1
    m["oracle"]+=q in known
    for arm in ARMS:
        m[arm]+=q in arms[arm]
    m["wins"]+=q in arms["Blend"] and q not in arms["Search"]
    m["losses"]+=q in arms["Search"] and q not in arms["Blend"]


def measure(old,raw):
    search,opens=raw
    assert [list(words) for words,calls in old]==[words for end,words in search]
    stamp=[t for t,w in search]
    assert stamp==sorted(set(stamp))
    old_index={t:i for i,(w,calls) in enumerate(old) for t,file in calls}
    assert len(old_index)==sum(len(calls) for w,calls in old)
    starts={s:(end,f) for s,end,f in opens}
    assert len(starts)==len(opens) and list(starts)==sorted(starts)
    assert all(starts[t][1]==f for w,calls in old for t,f in calls)
    fixed=[[] for _ in old]
    hist=Counter(all_reads=len(opens),old_before=len(opens)-len(old_index))
    bins={k:Counter() for k in ("native_confirmed_first","native_confirmed_repeat","block_first","block_repeat")}
    assignments=[]
    per_file={}
    observed=set()
    example=None
    for start,end,file in opens:
        native=bisect_left(stamp,start)-1
        # Independent literal strict-time join (also checks searches within a parallel batch).
        assert native==max((j for j,t in enumerate(stamp) if t<start),default=-1)
        orig=old_index.get(start,-1)
        assert orig==-1 or stamp[orig]<start
        assignments.append([start,end,orig,native])
        hist["reassigned"]+=orig!=native
        hist["enters_with_native_timing"]+=orig<0<=native
        hist["leaves_with_native_timing"]+=native<0<=orig
        hist["moved_between_visible_sources"]+=0<=orig!=native and native>=0
        if orig>=0:
            previous=next((k for k in range(orig,-1,-1) if file in search[k][1]),None)
            lag=None if previous is None else orig-previous+1
            bins["block_repeat" if file in observed else "block_first"][demand.bin_lag(lag)]+=1
            observed.add(file)
        if native<0:
            hist["native_before"]+=1
        else:
            fixed[native].append((start,file))
            hist["native_reads"]+=1
            prior=per_file.get(file,[])
            known_after=any(s>stamp[0] and e<start for s,e in prior)
            known_whole=any(e<start for s,e in prior)
            previous=next((k for k in range(native,-1,-1) if file in search[k][1]),None)
            lag=None if previous is None else native-previous+1
            bins["native_confirmed_repeat" if known_after else "native_confirmed_first"][demand.bin_lag(lag)]+=1
            hist["novel_after_first_search"]+=not known_after
            hist["not_confirmed_anywhere_before_start"]+=not known_whole
            if lag is not None and lag>=2:
                hist["old_first_visible"]+=not known_after
                hist["old_first_whole_confirmed"]+=not known_whole
                hist["old_first_whole_start"]+=not prior
            if orig!=native and example is None:
                example=dict(read_start=start,read_end=end,old_index=orig,new_index=native,
                    old_search_end=stamp[orig] if orig>=0 else None,new_search_end=stamp[native])
        per_file.setdefault(file,[]).append((start,end))
    assert hist["all_reads"]==hist["native_before"]+hist["native_reads"]
    metrics={l:Counter() for l in LAYERS}
    prefix=[]
    old_open=[]
    hidden_unique=set()
    for i,((words,calls),(cut,row)) in enumerate(zip(old,search)):
        prefix.append(row)
        nonvisible=[s for s,q in old_open if starts[s][0]>=cut]
        hist["not_started_pairs"]+=sum(s>=cut for s in nonvisible)
        hist["pending_pairs"]+=sum(s<cut for s in nonvisible)
        hist["affected_forecasts"]+=bool(nonvisible)
        hidden_unique.update(nonvisible)
        old_q=calls[0][1] if calls else None
        new_q=fixed[i][0][1] if fixed[i] else None
        hist["changed_target_file_or_presence"]+=old_q!=new_q
        hist["same_target_start"]+=bool(fixed[i] and calls and fixed[i][0][0]==calls[0][0])
        naive=[f for t,f in old_open]
        confirmed=[f for t,f in old_open if starts[t][0]<cut]
        true_history=[f for s,e,f in opens if stamp[0]<s and e<cut]
        assert all(stamp[i]<s and (i+1==len(stamp) or s<stamp[i+1]) for s,q in fixed[i])
        for stage,visible,label in (("projected",naive,old_q),("receipt_gated",confirmed,old_q),("native",true_history,new_q)):
            arms,union=demand.candidates(prefix,visible)
            add_forecast(metrics[stage],arms,union,label)
        old_open.extend((s,q) for s,q in calls)
    hist["unique_hidden_reads"]=len(hidden_unique)
    hist["sessions_with_hidden"]=bool(hidden_unique)
    return dict(counts=dict(hist),layers={l:dict(m) for l,m in metrics.items()},
                lags={k:dict(v) for k,v in bins.items()}),assignments,example


def collect_layer(rows,stage):
    active=[r for r in rows if r["layers"][stage].get("targets",0)]
    groups=sorted({r["project"] for r in active})
    ids=[groups.index(r["project"]) for r in active]
    draws=np.random.default_rng(860733).integers(len(groups),size=(10000,len(groups)))
    den=np.bincount(ids)[draws].sum(1)
    diff=np.array([(r["layers"][stage]["Blend"]-r["layers"][stage]["Search"])/r["layers"][stage]["targets"] for r in active])
    b=np.bincount(ids,weights=diff)[draws].sum(1)/den
    total=Counter()
    for r in rows:
        total.update(r["layers"][stage])
    assert total["wins"]-total["losses"]==total["Blend"]-total["Search"]
    return dict(totals=dict(total),active=len(active),projects=len(groups),mean=float(diff.mean()),
                ci95=np.quantile(b,[.025,.975]).tolist())


def check_old(cases,frozen):
    for sid,ref in frozen.items():
        m=cases[sid]["layers"]["projected"]
        if "forecast_targets" in ref:
            assert ref["forecast_targets"]==m.get("targets",0)
            for name in ARMS:
                assert m.get(name,0)==ref.get("hit_"+name,0)
        elif "forecasts" in ref and "targets" in ref:
            assert ref["targets"]==m.get("targets",0)
            for name in ("Latest","Search","Read","Blend"):
                assert m.get(name,0)==ref.get(name,0)
        if "before" in ref:
            assert cases[sid]["counts"]["old_before"]==ref.get("before",0)
            for idx,group in (("block_first","first"),("block_repeat","repeat")):
                assert all(cases[sid]["lags"][idx].get(b,0)==ref.get(group+"_"+b,0) for b in demand.BINS)


def save(name,value,verify):
    f=HERE/name
    if verify:
        assert demand.load(f)==value
    else:
        body=(json.dumps(value,separators=(",",":"),sort_keys=True)+"\n").encode()
        with f.open("xb") as h:
            h.write(gzip.compress(body,mtime=0) if name.endswith(".gz") else body)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    raw=demand.load(HERE/"native.json.gz")
    rejected=demand.load(HERE/"other_starts.json.gz")
    bank={}
    joins={}
    examples={}
    for panel,sid,task,project,records in cohorts():
        row,edges,example=measure(records,raw[sid])
        row["counts"]["other_starts"]=len(rejected[sid])
        assert sid not in bank
        bank[sid]=dict(panel=panel,task=task,project=project,**row)
        joins[sid]=edges
        if example and panel not in examples:
            examples[panel]=dict(session=sid,**example)
    assert set(raw)==set(rejected)==set(bank)
    refs={r["session"]:r["counts"] for r in demand.load(DEMAND/"task_metrics.json.gz")}
    refs.update({r["session"]:r["counts"] for r in demand.load(CONF/"task_metrics.json.gz")})
    assert set(refs)==set(bank)
    check_old(bank,refs)
    report={}
    for panel in sorted({r["panel"] for r in bank.values()}):
        group=[r for sid,r in sorted(bank.items()) if r["panel"]==panel]
        hist=Counter()
        bins={}
        for r in group:
            hist.update(r["counts"])
            for k,v in r["lags"].items():
                bins.setdefault(k,Counter()).update(v)
        report[panel]=dict(sessions=len(group),counts=dict(hist),lags={k:dict(v) for k,v in bins.items()},
                           layers={stage:collect_layer(group,stage) for stage in LAYERS},example=examples.get(panel))
    save("assignments.json.gz",joins,args.verify)
    save("task_metrics.json.gz",bank,args.verify)
    save("results.json",report,args.verify)
    for panel,stats in report.items():
        print(panel,stats["counts"]["reassigned"],
              [(stage,stats["layers"][stage]["totals"]["targets"],stats["layers"][stage]["totals"]["Search"],
                stats["layers"][stage]["totals"]["Blend"]) for stage in LAYERS],
              stats["layers"]["native"]["mean"],stats["layers"]["native"]["ci95"])


if __name__=="__main__":
    main()
