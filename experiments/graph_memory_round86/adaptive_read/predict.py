"""Predict the next Read; update a session mixture only from previously confirmed outcomes."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from math import isclose, log
from pathlib import Path
import sys

import numpy as np

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
CONF=HERE.parent/"demand/confirmation"
sys.path.insert(0,str(CONF))
import confirm
sys.path.insert(0,str(EXP/"graph_memory_round84/codec"))
import snapshot
METHODS=("Search","Search8","FreshGate5","Window2_5","Blend8","Static","Adaptive")
SEED=860817
PRIOR=(2.,1.,1.)


def weights(values):
    total=sum(values)
    return [v/total for v in values]


def ranked_dist(sequence):
    result=Counter()
    for rank,file in enumerate(sequence,1):
        result[file]+=1/(rank*(rank+1))
    total=sum(result.values())
    return {f:v/total for f,v in result.items()}


def experts(sources, visible):
    searches=list(reversed(sources[-8:]))
    reads=list(reversed(visible[-8:]))
    order=list(dict.fromkeys([f for row in searches for f in row]+reads))
    fresh=ranked_dist(searches[0])
    old=Counter()
    for lag,row in enumerate(searches,1):
        for f,v in ranked_dist(row).items():
            old[f]+=v/(lag*(lag+1))
    signals=[fresh,old,ranked_dist(reads)]
    probability=[]
    for signal in signals:
        total=sum(signal.values())
        mass=[.95*signal.get(f,0)/total+.05/len(order) if total else 1/len(order) for f in order]
        assert isclose(sum(mass),1.,abs_tol=1e-12)
        probability.append(dict(zip(order,mass)))
    return order,probability


def mixture(pool,experts,counts):
    mass=weights(counts)
    score={f:sum(v*e[f] for v,e in zip(mass,experts)) for f in pool}
    # Avoid accidental machine-roundoff tie breaks for mathematically equal scores.
    ranking=sorted(pool,key=lambda f:-round(score[f],15))[:5]
    return ranking,score


def inputs():
    ext=HERE.parent/"external"
    catalog=confirm.read(ext/"catalog.json.gz")["selected"]
    for sid,events in sorted(confirm.read(ext/"inputs.json.gz").items()):
        v=catalog[sid]
        yield "Spring4",sid,v["task"],v["project"],events
    for panel in snapshot.PANELS:
        for sid,task,project,rows in snapshot.sessions(panel):
            yield panel,sid,task,project,[(r.words,r.queries) for r in rows]


def simulate(records,clock):
    """The learner receives supervision only after its captured availability timestamp."""
    stats=Counter()
    scores={name:Counter() for name in METHODS}
    ledger=[]
    seen=[]
    opened=[]
    feedback=[]
    past=[]
    params=list(PRIOR)
    nupdates=0
    assert len(records)==len(clock)
    for i,((words,calls),(cut,attempts)) in enumerate(zip(records,clock)):
        # Add one uniformly so that possible identifier zero cannot collide with the old R83 sentinel.
        row=tuple(f+1 for f in words)
        accepted=[(s,f+1) for s,f in calls]
        assert [s for s,e,ok in attempts if ok]==[s for s,q in accepted]
        assert [s for s,e,ok in attempts]==sorted(s for s,e,ok in attempts)
        assert not i or clock[i-1][0]<cut
        assert all(end is None or start<end for start,end,ok in attempts)
        seen.append(row)
        newly_ready=sorted((r for r in feedback if r[0] is not None and r[0]<cut),key=lambda r:(r[0],r[1]))
        feedback=[r for r in feedback if r[0] is None or r[0]>=cut]
        for ready,idx,credit in newly_ready:
            for j in range(len(params)):
                params[j]+=credit[j]
            nupdates+=1
        strict=[(start,f,head) for start,end,f,head in opened if end<cut]
        strict.sort()
        files=[f for _,f,_ in strict]
        stats["blocked_prior_reads"]+=len(opened)-len(strict)
        stats["delayed_feedback_at_forecasts"]+=len(feedback)
        assert isclose(sum(params),sum(PRIOR)+nupdates,abs_tol=1e-11)
        # At this boundary the newest observation is the current completed search.
        queries=[(j+1,r) for j,r in enumerate(seen)]
        prior_reads=[(j+1,f,head) for j,(s,f,head) in enumerate(strict)]
        queries=[(t+len(prior_reads),r) for t,r in queries]
        controls,_,known=confirm.advise(seen,files,queries,prior_reads)
        pool,probs=experts(seen,files)
        answers={m:controls[m] for m in ("Search","FreshGate5","Window2_5","Blend8")}
        answers["Search8"]=pool[:5]
        for name,c in (("Adaptive",params),("Static",PRIOR)):
            answers[name],dist=mixture(pool,probs,c)
            if name=="Adaptive":
                adaptive_dist=dist
            else:
                static_dist=dist
        assert all(len(v)==len(set(v))<=5 for v in answers.values())
        assert all(set(answers[m])<=set(pool) for m in METHODS if m!="Search")
        assert set(pool)<=known

        target=accepted[0][1] if accepted else None
        stats["forecasts"]+=1
        stats["all_starts"]+=len(attempts)
        stats["accepted_starts"]+=len(accepted)
        stats["target"]+=bool(accepted)
        stats["changed_any_forecast"]+=set(answers["Static"])!=set(answers["Adaptive"])
        available=target in pool
        if accepted:
            stats["ceiling"]+=available
            stats["after_update"]+=bool(nupdates)
            stats["changed_forecast"]+=set(answers["Static"])!=set(answers["Adaptive"])
            for name in METHODS:
                rank=answers[name].index(target)+1 if target in answers[name] else 0
                scores[name]["hit5"]+=bool(rank)
                scores[name]["hit1"]+=(rank==1)
                scores[name]["rr5"]+=(1/rank if rank else 0)
                hit=bool(rank)
                adaptive_hit=target in answers["Adaptive"]
                scores[name]["gained_by_adaptive"]+=adaptive_hit and not hit
                scores[name]["lost_by_adaptive"]+=hit and not adaptive_hit
            if available:
                scores["Adaptive"]["nll"]+=-log(adaptive_dist[target])
                scores["Static"]["nll"]+=-log(static_dist[target])
                # Keep the distribution actually issued at prediction time for delayed feedback.
                support=[pi*e[target] for pi,e in zip(weights(params),probs)]
                ends=[end for start,end,ok in attempts if start<=accepted[0][0]]
                when=max(ends) if ends and all(t is not None for t in ends) else None
                feedback.append((when,i,weights(support)))
        ledger.append([cut, nupdates,len(strict),weights(params),[answers[m] for m in METHODS],target,
                       adaptive_dist.get(target),static_dist.get(target)])
        finished={s:e for s,e,ok in attempts if ok}
        for s,f in accepted:
            e=finished[s]
            assert e is not None and s<e
            opened.append((s,e,f,row[0]))
            past.append(f)
    return dict(counts=dict(stats),methods={k:dict(v) for k,v in scores.items()},last_weights=weights(params)),ledger


def audit_future():
    data=[([10,20],[(3,10)]),([12,20],[(6,20)]),([13,15],[(9,13)]),([14,18],[])]
    clock=[[1,[[3,7,True]]],[4,[[6,8,True]]],[8,[[9,11,True]]],[12,[]]]
    result,pred=simulate(data,clock)
    alt=[([10,20],[(3,20)]),([12,20],[(6,99)]),([19,17],[])]
    other,after=simulate(alt,[clock[0],clock[1],[8,[]]])
    assert pred[0][:5]==after[0][:5] and pred[1][:5]==after[1][:5]
    assert [r[1] for r in pred]==[0,0,1,3]
    assert [r[2] for r in pred]==[0,0,1,3]
    # Even though the target completed at 5, an earlier unresolved read hides the outcome.
    case=[([1],[(4,1)]),([3],[]),([5],[])]
    _,f=simulate(case,[[1,[[2,9,False],[4,5,True]]],[7,[]],[10,[]]])
    assert [row[1] for row in f]==[0,0,1]


def ci(rows,fn,denom):
    active=[r for r in rows if r["counts"].get(denom,0)]
    groups=sorted({r["project"] for r in active})
    ids=[groups.index(r["project"]) for r in active]
    values=np.array([fn(r)/r["counts"][denom] for r in active])
    draws=np.random.default_rng(SEED).integers(len(groups),size=(10000,len(groups)))
    out=np.bincount(ids,weights=values)[draws].sum(1)/np.bincount(ids)[draws].sum(1)
    return dict(mean=float(values.mean()),ci95=np.quantile(out,[.025,.975]).tolist(),n=len(active),projects=len(groups),
                positive=int((values>0).sum()),ties=int((values==0).sum()),negative=int((values<0).sum()))


def summary(rows):
    c=Counter()
    total={m:Counter() for m in METHODS}
    for r in rows:
        c.update(r["counts"])
        for m in METHODS:
            total[m].update(r["methods"][m])
    contrasts={}
    for m in METHODS[:-1]:
        contrasts[m]=ci(rows,lambda r:r["methods"]["Adaptive"].get("hit5",0)-r["methods"][m].get("hit5",0),"target")
    secondary={f:ci(rows,lambda r:r["methods"]["Adaptive"].get(f,0)-r["methods"]["Static"].get(f,0),
                     "ceiling" if f=="nll" else "target") for f in ("hit1","rr5","nll")}
    w=np.array([r["last_weights"] for r in rows if r["counts"].get("forecasts",0)])
    return dict(sessions=len(rows),counts=dict(c),methods={m:dict(v) for m,v in total.items()},
                contrast_hit5=contrasts,adaptive_minus_static=secondary,last_weights_mean=w.mean(0).tolist())


def save(name,value,verify):
    f=HERE/name
    if verify:
        assert confirm.read(f)==value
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
    audit_future()
    clocks=confirm.read(HERE/"receipts.json.gz")
    old={r["session"]:r for r in confirm.read(CONF/"task_metrics.json.gz")}
    events={}
    metrics={}
    for panel,sid,task,project,records in inputs():
        data,steps=simulate(records,clocks[sid])
        if sid in old:
            # Independently reproduce old projected policies before accounting for receipt delays.
            projected=confirm.evaluate(records)
            assert projected==old[sid]["counts"] and old[sid]["task"]==task
        events[sid]=steps
        metrics[sid]=dict(panel=panel,task=task,project=project,**data)
    assert set(metrics)==set(clocks)
    out={p:summary([r for r in metrics.values() if r["panel"]==p]) for p in sorted({r["panel"] for r in metrics.values()})}
    out["registered_transfer"]=all(out[p]["contrast_hit5"]["Static"]["ci95"][0]>0 for p in ("Claude3","Claude4"))
    save("predictions.json.gz",{"methods":METHODS if not args.verify else list(METHODS),"sessions":events},args.verify)
    save("task_metrics.json.gz",metrics,args.verify)
    save("results.json",out,args.verify)
    for p,r in out.items():
        if isinstance(r,dict):
            print(p,r["counts"]["target"],{k:t.get("hit5",0) for k,t in r["methods"].items()},r["contrast_hit5"]["Static"])


if __name__=="__main__":
    main()
