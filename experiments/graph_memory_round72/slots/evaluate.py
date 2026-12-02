"""Compare exact per-class prefixes, uniform truncation and the feasible candidate union."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from io72 import R71, read, save
sys.path.insert(0,str(R71/"groups_external"))
from core import windows as external_windows
from cohorts import compile_memory, top, inventory

KS=(1,3,5)


def windows():
    data=read(R71/"external_content/events.json.gz")
    roster=read(R71/"external_content/roster.json.gz")
    for sid, v in data.items():
        events = v["expanded"]
        for stop in range(1,len(events)+1):
            es=[(d,ids) for _,d,ids in events[max(0,stop-16):stop]]
            yield dict(run="2",session=sid,task=roster[sid]["task"],stop=stop,
                       events=es,blocks=[1<<i for i in range(len(es))])
    for name in ("3","4"):
        yield from external_windows(name)


def legal(groups,required):
    masks = [required]
    for g in groups:
        if not g&required:
            masks += [g|mask for mask in masks]
    return masks


def prepare(events):
    from math import lcm
    unit=lcm(*(d for d,_ in events))
    return [(1<<i,unit//d,ids) for i,(d,ids) in reversed(list(enumerate(events)))]


def reference(prepared,mask,cap=None):
    total={}
    for bit,weight,ids in prepared:
        if mask&bit:
            for p in ids if cap is None else ids[:cap]:
                total[p]=total.get(p,0)+weight
    # Insertion order encodes latest retained occurrence followed by original position.
    return sorted(total,key=total.get,reverse=True)


def evaluate(w):
    es, blocks=w["events"],w["blocks"]
    raw_ids=set(p for _,ids in es for p in ids)
    raw_n=sum(len(ids) for _,ids in es)
    compiled={k:compile_memory(es,k) for k in KS}
    prepared=prepare(es)
    fixed=blocks[-1]
    indep=legal([1<<j for j in range(len(es))],fixed)
    grouped=set(legal(blocks,fixed))
    by_mode={}
    for mode in (["independent"] if w["run"]=="2" else ["independent","grouped"]):
        by_mode[mode]={"n":0,"support":{},"bad":Counter(),"badset":Counter(),"digest":sha256()}
    # A grouped legal world is always also legal under the matched independent policy.
    for mask in indep:
        actual=reference(prepared,mask)
        trunc={}
        for k in KS:
            assert top(compiled[k],mask)==actual[:k],(w["session"],w["stop"],k,mask)
            trunc[k]=reference(prepared,mask,k)[:k]
        for mode, stats in by_mode.items():
            if mode=="grouped" and mask not in grouped:
                continue
            stats["n"]+=1
            stats["digest"].update((str(mask)+"/"+",".join(map(str,actual[:5]))+"\n").encode())
            for j,p in enumerate(actual,1):
                stats["support"][p]=stats["support"].get(p,0)|(1<<(j-1))
            for k in KS:
                stats["bad"][k]+=trunc[k]!=actual[:k]
                stats["badset"][k]+=set(trunc[k])!=set(actual[:k])
    report={}
    for mode,stats in by_mode.items():
        support=stats["support"]
        rows={}
        for k in KS:
            ideal={p for p,slots in support.items() if slots&((1<<k)-1)}
            kept=inventory(compiled[k])
            rows[str(k)]=dict(**kept,ideal_ids=len(ideal),ideal_all_occurrences=sum(p in ideal for _,ids in es for p in ids),
                              truncated_order_errors=stats["bad"][k],truncated_set_errors=stats["badset"][k])
        # Slot 2 lies in inclusive extrema exactly when a possible best is at most 2 and a worst at least 2.
        interval_candidates={p for p,s in support.items() if s&3 and s.bit_length()>=2}
        holes=[p for p in interval_candidates if not support[p]&2]
        report[mode]=dict(worlds=stats["n"],raw_ids=len(raw_ids),raw_occurrences=raw_n,sources=len(es),
                          exact_second=sum(bool(s&2) for s in support.values()),interval_second=len(interval_candidates),
                          false_second_ids=sorted(holes),metrics=rows,orders_sha256=stats["digest"].hexdigest())
    return report


def run():
    totals={}
    units={}
    allrows=[]
    for w in windows():
        by_mode=evaluate(w)
        row={k:w[k] for k in ("run","session","task","stop")}
        row["policies"]=by_mode
        allrows.append(row)
        for mode, data in by_mode.items():
            label=w["run"]+"/"+mode
            total=totals.setdefault(label,dict(common=Counter(),k={str(k):Counter() for k in KS}))
            tasks=units.setdefault(label,dict(all=set(),holes=set()))
            tasks["all"].add(w["task"])
            if data["false_second_ids"]: tasks["holes"].add(w["task"])
            c=total["common"]
            c["windows"]+=1
            for key in ("worlds","raw_ids","raw_occurrences","exact_second","interval_second"):
                c[key]+=data[key]
            c["holes"]+=len(data["false_second_ids"])
            c["windows_with_holes"]+=bool(data["false_second_ids"])
            for k,m in data["metrics"].items():
                total["k"][k].update(m)
    for label,unit in units.items():
        totals[label]["common"].update(tasks=len(unit["all"]),tasks_with_holes=len(unit["holes"]))
    return totals,allrows


if __name__=="__main__":
    verify="--verify" in sys.argv
    res,rows=run()
    save(HERE/"summary.json",res,verify)
    save(HERE/"per-window.json.gz",rows,verify)
    for label,v in res.items():
        print(label,v["common"],v["k"]["3"],flush=True)
