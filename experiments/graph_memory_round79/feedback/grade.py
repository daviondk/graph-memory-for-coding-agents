"""Paired official file-localization outcomes after the existence/forecast seal."""
import argparse
from collections import Counter, defaultdict
from math import isclose
from pathlib import Path
from statistics import mean
import sys
import numpy as np
from forecast import ARCH, EXP, HERE, KEYS, OLD, WRITERS, load, save, sha256

MAIN=("agentless","cosil","rrl")
RUNS=(1,2,3)
BASE="base"
POLICIES=[BASE]+[f"{writer}_{key}_{pool}" for writer in WRITERS for key in KEYS for pool in ("closed","open")]
PRIMARY=("outcome_edge_closed","proposal_edge_closed")
CONTRASTS=(PRIMARY,("outcome_edge_closed",BASE),("outcome_edge_closed","outcome_frequency_closed"),
           ("outcome_edge_open","proposal_edge_open"),("outcome_edge_open",BASE),
           ("outcome_edge_open","outcome_frequency_open"))


def outcomes():
    for path,sig in load(HERE/"seal.json").items():
        assert sha256((EXP/path).read_bytes()).hexdigest()==sig
    labels={r["id"]:set(r["gold"]) for r in load(OLD/"labels.jsonl.gz")}
    repo={r["id"]:r["repo"] for r in load(ARCH/"order/calendar.json")["rows"]}
    observed=[]
    outputs=defaultdict(dict)
    for row in load(HERE/"predictions.json.gz"):
        id_=row["id"]
        gold=labels[id_]
        if not gold:
            continue
        rank=row["rank"]
        head=rank[:3]
        tail=rank[3:]
        base=rank[3:4]
        r=dict(id=id_,repo=repo[id_],run=row["run"],method=row["method"],g=len(gold),n=min(4,len(rank)),
               prefix_tp=len(set(head)&gold),ceiling=len(set(head)&gold)+int(bool(set(tail)&gold)),
               candidates=len(tail))
        choices={BASE:(base[0] if base else None)}
        for w in WRITERS:
            for k in KEYS:
                for p in ("closed","open"):
                    choices[f"{w}_{k}_{p}"]=row["policies"][w][k][p]
        r["arms"]={}
        for arm,p in choices.items():
            returned=head+([p] if p is not None else [])
            assert len(set(returned))==len(returned)==r["n"] and (p is None or p not in head)
            if arm.endswith("closed"):
                assert p is None or p in tail
            outputs[row["method"],row["run"],arm][id_]=returned
            r["arms"][arm]=dict(tp=len(set(returned)&gold),changed=bool(base and base[0]!=p),
                                novel=p is not None and p not in rank,hit=p in gold)
        observed.append(r)
    return observed,labels,outputs


def metrics(rows,arm):
    n=sum(r["n"] for r in rows);g=sum(r["g"] for r in rows)
    tp=sum(r["arms"][arm]["tp"] for r in rows)
    return dict(tp=tp,fp=n-tp,fn=g-tp,n=n,g=g,p=tp/n if n else 0,r=tp/g if g else 0,
                f1=2*tp/(n+g) if n+g else 0)


def group_summary(rows,methods):
    by=defaultdict(list)
    for r in rows:
        if r["method"] in methods:
            by[r["method"],r["run"]].append(r)
    out={}
    for arm in POLICIES:
        cells=[metrics(cell,arm) for cell in by.values()]
        z={k:sum(v[k] for v in cells) for k in ("tp","n","g","fp","fn")}
        z.update({k:mean(v[k] for v in cells) for k in ("f1","p","r")})
        shifts=Counter()
        tasks=defaultdict(set)
        for cell in by.values():
            for r in cell:
                a=r["arms"][arm]
                if a["changed"]:
                    delta=a["tp"]-r["arms"][BASE]["tp"]
                    kind="gain" if delta>0 else "loss" if delta<0 else "neutral"
                    for key in (kind,"new_path" if a["novel"] else "reranked",("new_" if a["novel"] else "rerank_")+kind):
                        shifts[key]+=1;tasks[key].add(r["id"])
        z["changes"]=dict(shifts)
        z["distinct_tasks"]={k:len(v) for k,v in tasks.items()}
        out[arm]=z
    cap=mean(2*sum(r["ceiling"] for r in cell)/
             sum(r["g"]+r["n"] for r in cell) for cell in by.values())
    return dict(arms=out,closed_oracle_f1=cap)


def case_bootstrap(rows):
    methods=list(MAIN)
    cells=[(m,k) for m in methods for k in RUNS]
    ids=sorted({r["id"] for r in rows})
    groups={r["id"]:r["repo"] for r in rows}
    idx={(r["method"],r["run"],r["id"]):r for r in rows}
    blocks=[[i for i,id_ in enumerate(ids) if groups[id_]==site] for site in sorted(set(groups.values()))]
    rng=np.random.default_rng(79073)
    draws=np.concatenate([rng.choice(b,size=(10000,len(b)),replace=True) for b in blocks],axis=1)
    # Budgets agree case by case. Recompute the denominator in every sampled task set.
    denom=np.array([[idx[m,k,i]["g"]+idx[m,k,i]["n"] for i in ids] for m,k in cells])
    ds=denom[:,draws].sum(axis=2)
    result={}
    for a,b in CONTRASTS:
        gain=np.array([[idx[m,k,i]["arms"][a]["tp"]-idx[m,k,i]["arms"][b]["tp"] for i in ids] for m,k in cells])
        diff=(2*gain[:,draws].sum(axis=2)/ds).mean(axis=0)
        estimate=float((2*gain.sum(axis=1)/denom.sum(axis=1)).mean())
        result[a+" - "+b]=dict(delta=estimate,ci=np.quantile(diff,[.025,.975]).tolist(),
              task_gains=int((gain.sum(axis=0)>0).sum()),task_losses=int((gain.sum(axis=0)<0).sum()),
              task_zeros=int((gain.sum(axis=0)==0).sum()))
    return result


def score(verify,check_author):
    rows,labels,outputs=outcomes()
    assert len(rows)==336 and len({r["id"] for r in rows})==28
    reports={m:group_summary(rows,[m]) for m in (*MAIN,"locagent")}
    combined=group_summary(rows,MAIN)
    per_repo={k:group_summary([r for r in rows if r["repo"]==k],MAIN) for k in sorted({r["repo"] for r in rows})}
    boot=case_bootstrap(rows)
    baseline=load(ARCH/"order/results.json")["calendar"]["time"]["pooled"]["TOP4"]["mean_F1"]
    assert isclose(combined["arms"]["base"]["f1"],baseline,abs_tol=1e-14)
    pair=boot[" - ".join(PRIMARY)]
    assert isclose(pair["delta"],combined["arms"][PRIMARY[0]]["f1"]-combined["arms"][PRIMARY[1]]["f1"],abs_tol=1e-14)
    bank=load(HERE/"writes.json.gz")
    stats=dict(episodes=len(bank),addresses_per_policy=sum(len(v["outcome"]) for v in bank),
               different_records=sum(set(v["outcome"])!=set(v["proposal"]) for v in bank),
               replaced=sum(len(set(v["outcome"])-set(v["proposal"])) for v in bank))
    sr=dict(main=combined,by_method=reports,by_project=per_repo,paired=boot,writes=stats)
    save(HERE/"results.json",sr,verify)
    save(HERE/"paired.json.gz",rows,verify)
    if check_author:
        sys.path.insert(0,str(OLD))
        from score_edges import official
        micro=official()
        for (m,k,a),choices in outputs.items():
            target={i:v for i,v in labels.items() if v}
            ref=micro(choices,target)
            got=metrics([r for r in rows if (r["method"],r["run"])==(m,k)],a)
            for x,y in (("TP","tp"),("FP","fp"),("FN","fn"),("P","p"),("R","r"),("F1","f1")):
                assert isclose(ref[x],got[y],abs_tol=1e-12)
        print("Independent published scorer agreed for",len(outputs),"arm / localizer / run cells")
    print("Primary",pair,"matched write volume",stats)
    for k,out in combined["arms"].items():
        print(k,out["f1"],out["tp"],out["changes"])
    print("Closed-menu oracle",combined["closed_oracle_f1"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--upstream",action="store_true")
    args=cli.parse_args()
    score(args.verify,args.upstream)
