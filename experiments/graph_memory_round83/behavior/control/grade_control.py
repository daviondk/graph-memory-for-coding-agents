"""Independently replay sealed window scores and evaluate the length reassignment controls."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import permutations
from statistics import mean

import numpy as np

from forecast_control import ARMS, BASE, HERE, base, load, require, store


def ratio(a):
    return [a.numerator,a.denominator]


def independent_head(q,r,n):
    if not q or (r and r[0][0]>q[0][0]):
        return r[0][1] if r else 0
    values=defaultdict(list)
    for end,ids in q[:n]:
        for pos,code in enumerate(ids):
            values[code].append((Fraction(1,len(ids)),end,-pos))
    return max(values,key=lambda code:(sum(x[0] for x in values[code]),max(x[1:] for x in values[code])))


def replay(source,frozen):
    # Derive available rows afresh by cutting the chronological completion log at block start.
    flat=sorted(rs for _,_,items in source for rs in items)
    first={cut:starts[0] for cut,starts,_ in source if starts}
    recorded={s for _,s,_ in flat if s}
    actual={cut:first[cut] for cut in first if first[cut] in recorded}
    require(actual=={row[0]:row[1] for row in frozen["rows"]},"addressable first starts")
    mapping=defaultdict(list)
    for row in frozen["rows"]:
        cut,start,fill,mru,heads,key,span,old,past_count,total,one=row
        prev=[e for e in reversed(flat) if e[0]<cut]
        q=[(end,ids) for end,started,ids in prev if not started][:8]
        r=[(end,x) for end,started,x in prev if started][:8]
        ord_ids=list(dict.fromkeys([x for _,ids in q for x in ids]+[x for _,x in r]))
        recent=r[0][1] if r else ord_ids[0] if ord_ids else 0
        cutoff=next((i for i in range(1,len(q)) if set(q[i-1][1]).isdisjoint(q[i][1])),len(q))
        fresh=bool(q and (not r or q[0][0]>r[0][0]))
        pk=3 if not r else min(2,sum(end>r[0][0] for end,_ in q))
        require(key==[len(q),int(fresh),pk] and span==cutoff and mru==recent and fill==ord_ids[:3],
                "independent causal snapshot")
        require(heads==[recent]+[independent_head(q,r,n) for n in range(1,len(q)+1)],
                "independent head for every length")
        mapping[tuple(key)].append(row)
    hist={tuple(key):counts for key,counts in frozen["strata"]}
    for key,rows in mapping.items():
        counts=hist[key]
        require(counts==[sum(row[6]==n for row in rows) for n in range(key[0]+1)],"exact length frequencies")
        require(counts==[sum(row[-1]==n for row in rows) for n in range(key[0]+1)],"matched shuffled lengths")
    require(set(hist)==set(mapping),"frozen strata")
    return mapping


def evaluate_cell(rows,targets):
    lens=Counter(row[6] for row in rows)
    ncell=len(rows)
    hits={}
    allrows=[]
    for row in rows:
        cut,start,fill,mru,heads,key,span,past,available,stored,one=row
        target=targets[start]
        require(target,"observed opening")
        n=key[0]
        ranks={h:base.rankings(fill,[h])[0] for h in [*heads,mru]}
        changed_prob=Fraction(sum(c for sz,c in lens.items() if heads[sz]!=heads[span]),ncell)
        cmp_heads=[heads[span],None,heads[one],heads[past],heads[min(1,n)],heads[min(2,n)],
                   heads[min(4,n)],heads[n],mru]
        scores={}
        for k in (1,3):
            values={h:int(target in rr[:k]) for h,rr in ranks.items()}
            expectation=Fraction(sum(c*values[heads[sz]] for sz,c in lens.items()),ncell)
            scores[k]=[Fraction(values[h]) if h is not None else expectation for h in cmp_heads]
            hits[start,k]=[values[h] for h in heads]
        allrows.append(dict(scores=scores,mixed=len(lens)>1,
                  can_change=any(heads[sz]!=heads[span] for sz in lens),
                  one_changed=heads[one]!=heads[span],expected_changes=changed_prob,
                  past_used=available>0, past_slots=stored,span=span,n=n))
    if ncell<=5:
        # Count realized hits over all permutations, including duplicated lengths.
        src=[row[6] for row in rows]
        for k in (1,3):
            sums=[sum(hits[row[1],k][sz] for row,sz in zip(rows,ids,strict=True)) for ids in permutations(src)]
            require(Fraction(sum(sums),len(sums))==sum(v["scores"][k][1] for v in allrows),
                    "explicit permutations and analytic expectation")
    return allrows


def summary(task_rows,mixed):
    selected={tid:[r for r in rows if not mixed or r["mixed"]] for tid,rows in sorted(task_rows.items())}
    active=[rows for rows in selected.values() if rows]
    if not active:
        return dict(n=0,tasks=0)
    allrows=[row for rs in active for row in rs]
    result=dict(n=len(allrows),tasks=len(active),
                tasks_with_possible_change=sum(any(r["can_change"] for r in rows) for rows in active),
                possible_change=sum(r["can_change"] for r in allrows),
                once_changed=sum(r["one_changed"] for r in allrows),
                expected_changes=float(sum(r["expected_changes"] for r in allrows)),
                past_available=sum(r["past_used"] for r in allrows),
                max_past_at_decision=max(r["past_slots"] for r in allrows))
    for k in (1,3):
        data=np.asarray([[float(sum(r["scores"][k][j] for r in rows)/len(rows)) for j in range(len(ARMS))]
                         for rows in active])
        metric={}
        rng=np.random.default_rng(830419)
        samples=rng.integers(len(data),size=(10000,len(data)))
        for j,arm in enumerate(ARMS):
            pooled=sum(row["scores"][k][j] for row in allrows)
            diff=data[:,0]-data[:,j]
            metric[arm]=dict(hits=ratio(pooled),macro=float(data[:,j].mean()),
                             delta=float(diff.mean()),ci=np.quantile(diff[samples].mean(axis=1),[.025,.975]).tolist(),
                             task_wins=int((diff>0).sum()),task_losses=int((diff<0).sum()))
        result[str(k)]=metric
    return result


def grade(verify):
    seal=load("seal.json")
    require(tuple(seal["arms"])==ARMS and seal["parent_seal"]==base.digest(BASE/"seal.json"),"parents")
    for f,h in seal["files"].items():
        require(base.digest(HERE/f)==h,"sealed control")
    for f,h in base.get("seal.json")["files"].items():
        require(base.digest(BASE/f)==h,"sealed parent input")
    data=load("forecasts.json.gz")
    inputs=base.get("inputs.json.gz")
    truth=base.get("targets.json.gz")
    roster=base.get("roster.json.gz")
    task_data={"1":{},"2":{}}
    counts={r:Counter() for r in task_data}
    ledger={r:{} for r in task_data}
    for sid,v in sorted(data.items()):
        r,tid=roster[sid]["run"],roster[sid]["task"]
        mapping=replay(inputs[sid],v)
        targets=dict(truth[sid])
        rowset=[]
        c=counts[r]
        c["cells"]+=len(mapping)
        for key,rows in mapping.items():
            spans={row[6] for row in rows}
            c["mixed_cells"]+=len(spans)>1
            c["singleton_cells"]+=len(rows)==1
            c["cells_checked_by_explicit_permutations"]+=len(rows)<=5
            rowset.extend(evaluate_cell(rows,targets))
        require(tid not in task_data[r],"unique task in panel")
        task_data[r][tid]=rowset
        c["max_session_past_lengths"]=max(c["max_session_past_lengths"],v["stored_past_lengths"])
        ledger[r][tid]=dict(n=len(rowset),mixed=sum(x["mixed"] for x in rowset),
                hits={arm:[ratio(sum(r["scores"][k][j] for r in rowset)) for k in (1,3)]
                      for j,arm in enumerate(ARMS)})
    parent=base.get("results.json")
    out={}
    for run,t in task_data.items():
        overall=summary(t,False)
        out[run]=dict(primary=overall,mixed=summary(t,True),strata=dict(counts[run]))
        for k in ("1","3"):
            for arm in ("OverlapSuffix","Window4","Window8","MRU"):
                a=overall[k][arm]
                b=parent[run]["primary"][k]["methods"][arm]
                require(a["hits"]==[b["hits"],1] and abs(a["macro"]-b["macro"])<1e-12,"parent scores")
        print(run,overall["n"],overall["1"]["ShuffleMean"])
    store("task-metrics.json.gz",ledger,verify)
    store("results.json",out,verify)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    grade(cli.parse_args().verify)

