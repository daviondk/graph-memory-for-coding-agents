"""Grade stateful expert selection with whole-task paired resampling."""
import argparse
from collections import Counter, defaultdict
from statistics import mean

import numpy as np

from predict_online import EXP, HERE, PRIORITY, load, save, sha

ARMS=("Leader",*PRIORITY)
LABELS=EXP/"graph_memory_round79/write/branches/reads.json.gz"


def populations(family,fore,rows):
    observed={}
    by_id=defaultdict(list)
    for r in rows:
        k=tuple(r["node"])
        assert k not in observed and (fore[k]["call"],fore[k]["prefix"])==(r["call"],r["prefix"])
        observed[k]=r["target"]
        if r["call"]:
            by_id[r["call"]].append(k)
    if family!="codestory":
        return observed,observed
    unique={}
    for group in by_id.values():
        contexts={(fore[k]["prefix"],fore[k]["search_sha"]) for k in group}
        if len(contexts)!=1 or fore[group[0]]["prefix"] is None:
            continue
        assert len({observed[k] for k in group})==1
        k=min(group)
        unique[k]=observed[k]
    return unique,observed


def summarize(traces):
    groups=defaultdict(list)
    total=Counter(trajectories=len(traces))
    choices=Counter()
    for t in traces:
        rows=t["rows"]
        groups[t["uid"]].extend(rows)
        total["no_reads"]+=int(not rows)
        total["reads"]+=len(rows)
        for r in rows:
            choices[r["chosen"]]+=1
            total.update({key:r[key] for key in ("cold","in_pool","slots1","slots3","disagree1",
                                                   "oracle1","oracle3","tied_experts","tied_with_different_first")})
    total["all_task_ids"]=len(groups)
    valid={t:r for t,r in sorted(groups.items()) if r}
    out={}
    per_task={}
    for k in (1,3):
        metrics={}
        macro={}
        for m in ARMS:
            counts={t:[int(0<th["rank_hit"][m]<=k) for th in rs] for t,rs in valid.items()}
            macro[m]={t:mean(h) for t,h in counts.items()}
            for t,h in counts.items():
                per_task.setdefault(t,dict(n=len(h),hits={}));per_task[t]["hits"].setdefault(m,{})[k]=sum(h)
            yes=sum(sum(h) for h in counts.values())
            n=sum(len(h) for h in counts.values())
            metrics[m]=dict(hits=yes,reads=n,tasks=len(counts),micro=yes/n,task_mean=mean(macro[m].values()))
        diffs={}
        for m in PRIORITY:
            ds=np.array([macro["Leader"][t]-macro[m][t] for t in valid])
            rng=np.random.default_rng(810117)
            boot=rng.choice(ds,size=(10000,len(ds)),replace=True).mean(axis=1)
            allrows=[r for rs in valid.values() for r in rs]
            row_delta=[int(0<r["rank_hit"]["Leader"]<=k)-int(0<r["rank_hit"][m]<=k) for r in allrows]
            diffs[m]=dict(delta=float(ds.mean()),ci=list(np.quantile(boot,[.025,.975])),
                          task_wins=int((ds>0).sum()),task_losses=int((ds<0).sum()),task_ties=int((ds==0).sum()),
                          differing_outputs=sum(r["different1" if k==1 else "different3"][m] for r in allrows),
                          row_wins=row_delta.count(1),row_losses=row_delta.count(-1))
        out[k]=dict(methods=metrics,leader_minus=diffs)
    return dict(coverage=total,chosen=choices,top=out),per_task


def score(verify):
    for rel,h in load(HERE/"seal.json").items():
        assert sha(EXP/rel)==h
    preds={(r["family"],r["uid"]):{tuple(v["node"]):v for v in r["rows"]} for r in load(HERE/"predictions.json.gz")}
    labels={(r["family"],r["uid"]):r["reads"] for r in load(LABELS)}
    assert labels.keys()==preds.keys()
    panels=defaultdict(list)
    for (f,u),p in sorted(preds.items()):
        pops=populations(f,p,labels[f,u])
        for name,targets in zip(("unique","occurrences"),pops):
            scores=[]
            for node,target in sorted(targets.items()):
                v=p[node]
                ranks=v["rank"]
                hi=max(v["before"].values())
                tied=[m for m,x in v["before"].items() if x==hi]
                n=len(v["pool"])
                assert all(len(rr)==min(3,n) and len(rr)==len(set(rr)) for rr in ranks.values())
                scores.append(dict(node=list(node),chosen=v["chosen"],cold=int(n==0),in_pool=int(target in v["pool"]),
                    slots1=min(1,n),slots3=min(3,n),disagree1=int(len({tuple(rr[:1]) for rr in ranks.values()})>1),
                    tied_experts=int(len(tied)>1),tied_with_different_first=int(len({tuple(ranks[m][:1]) for m in tied})>1),
                    oracle1=int(any(target in ranks[m][:1] for m in PRIORITY)),oracle3=int(any(target in ranks[m] for m in PRIORITY)),
                    rank_hit={m:rr.index(target)+1 if target in rr else 0 for m,rr in ranks.items()},
                    different1={m:int(ranks[m][:1]!=ranks["Leader"][:1]) for m in PRIORITY},
                    different3={m:int(set(ranks[m])!=set(ranks["Leader"])) for m in PRIORITY}))
            panels[name].append(dict(family=f,uid=u,rows=scores))
    result={"label_sha":sha(LABELS)}; tasks={}
    for name,p in panels.items():
        summary,t=summarize(p)
        result[name]={"all":summary}
        tasks[name]=t
        for f in sorted({r["family"] for r in p}):
            result[name][f]=summarize([r for r in p if r["family"]==f])[0]
    save(HERE/"results.json",result,verify)
    save(HERE/"task-metrics.json.gz",tasks,verify)
    save(HERE/"scores.json.gz",panels,verify)
    main=result["unique"]["all"]
    print("All",main["coverage"],"choices",main["chosen"])
    print("Primary",main["top"][1]["methods"]["Leader"],main["top"][1]["leader_minus"]["LastError"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    score(cli.parse_args().verify)
