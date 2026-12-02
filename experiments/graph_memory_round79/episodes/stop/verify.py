"""Audit repeated-episode stopping for majority and its failure modes using pinned counters."""
import argparse
from collections import Counter
from itertools import permutations
from pathlib import Path
import sys
import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from predict import SYSTEMS,KINDS,aggregate,get,RUN_SHA,previous

STRONG=HERE.parents[1]/"feedback/strong"
POLICIES=("majority","union","linked")
ORDERS=list(permutations(range(3)))
ORIGINAL="012"
ATTRS=("commit","repl_calls","root_iterations","tokens","input_tokens","output_tokens",
       "tool_calls","subagent_calls","turns","status","step_limit")
SEED=790523


def hash_json(value):
    return previous.sha256(previous.canonical(value)).hexdigest()


def source_data():
    rows=previous.load(STRONG/"inputs.json.gz")
    preds={(r["method"],r["id"],r["run"]):set(r["files"]) for r in rows if r["method"] in SYSTEMS}
    scope=previous.load(STRONG/"scope.json.gz")
    labels=previous.load(STRONG/"gold.json.gz")
    calendar,_=previous.histories()
    assert len(labels)==len(calendar)==29
    return preds,scope,labels,calendar


def project(preds,calendar):
    run=get("data/runs.json",RUN_SHA).json()["runs"]
    facts={}
    for system in SYSTEMS:
        group={}
        for i,info in sorted(calendar.items()):
            repo=info["repo"].split("/")[-1]
            trials=run[repo][system]
            assert len(trials)==len({r["file"] for r in trials})==3
            data=[]
            for j,tr in enumerate(trials,1):
                rec=tr["instances"][i]
                assert set(rec["pred"])==preds[system,i,j]
                # The shell & tool trace never enters the projection.
                counters={a:rec.get(a) for a in ATTRS}
                observed=sorted(set(rec["pred"]))
                config=tr["config"]
                item=dict(source_file=tr["file"],config=hash_json(config),
                          model=config.get("codex_model") or config.get("model"),
                          resumed=bool(config.get("resumed_from")),consultation=config.get("consultation"),
                          registry_map_only=config.get("registry_map_only"),
                          input=rec.get("input_tokens"),output=rec.get("output_tokens"),total=rec.get("tokens"),
                          pred_sha=hash_json(observed),counters_sha=hash_json(counters),
                          entry_sha=hash_json(rec),base_match=rec.get("commit")==info["base"])
                for key in ("input","output","total"):
                    assert item[key] is None or (type(item[key]) is int and item[key]>=0)
                data.append(item)
            group[i]=data
        facts[system]=group
    return facts


def scored(guess,truth):
    tp=len(guess&truth)
    return (tp,len(guess)-tp,len(truth)-tp)


def outcome(a,b,c,truth):
    sets=[a,b,c]
    counts=Counter(p for s in sets for p in s)
    votes={p for p,x in counts.items() if x>=2}
    diff=a^b
    computed=(a&b)|(diff&c)
    assert computed==votes
    stopped=a==b
    if stopped:assert votes==a
    full=dict(majority=votes,union=set.union(*sets),linked=set(aggregate(sets)["arms"]["linked"]))
    scores={}
    for name in POLICIES:
        normal=full[name]
        early=a if stopped else normal
        x,y=scored(normal,truth),scored(early,truth)
        eq_f1=(x[0]*(2*y[0]+y[1]+y[2])==y[0]*(2*x[0]+x[1]+x[2]))
        scores[name]=dict(full=x,early=y,changed=int(normal!=early),equal_f1_if_changed=int(normal!=early and eq_f1))
    return dict(stop=int(stopped),third=len(c),scanned_saved=len(c) if stopped else 0,
                outside=len(c-diff),hits=len(c&diff),membership_probes=len(diff),scores=scores)


def safe_ratio(num,den):
    return np.divide(num,den,out=np.zeros_like(num,dtype=float),where=den!=0)


def f1(rows):
    a=rows.T
    return safe_ratio(2*a[0],2*a[0]+a[1]+a[2])


def ci(values):
    return [float(v) for v in np.quantile(values,[.025,.975])]


def summarize(rows,registered_order):
    n=len(rows)
    repos=sorted({r["repo"] for r in rows})
    groups=[[i for i,r in enumerate(rows) if r["repo"]==repo] for repo in repos]
    rng=np.random.default_rng(SEED)
    sample=np.concatenate([rng.choice(g,size=(10000,len(g)),replace=True) for g in groups],axis=1) if registered_order else None
    stops=np.array([r["stop"] for r in rows])
    summary=dict(tasks=n,skip_attempts=int(stops.sum()),attempts=3*n,third_addresses=sum(r["third"] for r in rows),
                 skipped_scan_addresses=sum(r["scanned_saved"] for r in rows),outside_disagreement=sum(r["outside"] for r in rows),
                 positive_probes=sum(r["hits"] for r in rows),membership_probes=sum(r["membership_probes"] for r in rows))
    if registered_order:summary["attempt_fraction_ci"]=ci(stops[sample].sum(axis=1)/(3*n))
    for facet in ("input","output"):
        valid=np.array([all(x is not None for x in r[facet]) for r in rows])
        # Numerator and denominator both use complete triples.
        used=np.array([sum(r[facet]) if ok else 0 for r,ok in zip(rows,valid)])
        saved=np.array([r[facet][-1]*r["stop"] if ok else 0 for r,ok in zip(rows,valid)])
        result=dict(eligible=int(valid.sum()),total=int(used.sum()),saved=int(saved.sum()),
                    fraction=float(safe_ratio(saved.sum(),used.sum())))
        if registered_order:
            denom=used[sample].sum(axis=1)
            if np.all(denom>0):result["ci"]=ci(saved[sample].sum(axis=1)/denom)
        summary[facet]=result
    metrics={}
    for name in POLICIES:
        idx=[i for i,r in enumerate(rows) if r["gold_nonempty"]]
        mask=np.array([r["gold_nonempty"] for r in rows],dtype=int)
        full=np.array([r["scores"][name]["full"] for r in rows])*mask[:,None]
        early=np.array([r["scores"][name]["early"] for r in rows])*mask[:,None]
        x=float(f1(full.sum(axis=0)));y=float(f1(early.sum(axis=0)))
        v=dict(eligible=len(idx),full_f1=x,early_f1=y,delta=y-x,
               changed=sum(r["scores"][name]["changed"] for r in rows),
               equal_instance_f1_if_changed=sum(r["scores"][name]["equal_f1_if_changed"] for r in rows))
        if registered_order:
            v["delta_ci"]=ci(f1(early[sample].sum(axis=1))-f1(full[sample].sum(axis=1)))
        metrics[name]=v
    summary["metrics"]=metrics
    return summary


def audit(facts,inputs):
    preds,scope,labels,calendar=inputs
    results={};sensitivity={};per_case=[]
    for system in SYSTEMS:
        results[system]={}
        meta=Counter()
        for i in sorted(calendar):
            rec=facts[system][i]
            assert len({r["source_file"] for r in rec})==3
            meta["same_three_config"]+=len({r["config"] for r in rec})==1
            meta["resumed_file_task_records"]+=sum(r["resumed"] for r in rec)
            meta["tasks"]+=1
            meta["base_matches"]+=sum(r["base_match"] for r in rec)
            for x in ("entry_sha","pred_sha","counters_sha"):
                meta["same_three_"+x]+=len({r[x] for r in rec})==1
                meta["same_first_two_"+x]+=rec[0][x]==rec[1][x]
            meta["token_sum_eq"]+=sum(None not in (r["input"],r["output"],r["total"]) and r["input"]+r["output"]==r["total"] for r in rec)
        results[system]["metadata"]=dict(meta)
        for kind in KINDS:
            traces={p:[] for p in ORDERS}
            for i,info in sorted(calendar.items()):
                data=facts[system][i]
                raw=[preds[system,i,j] for j in (1,2,3)]
                scoped=[{p for p in s if kind=="PR_EXIST" or scope[p]} for s in raw]
                truth=set(labels[i][kind])
                for p in ORDERS:
                    r=outcome(*(scoped[j] for j in p),truth)
                    r.update(repo=info["repo"].split("/")[-1],id=i,gold_nonempty=bool(truth),
                             input=[data[j]["input"] for j in p],output=[data[j]["output"] for j in p])
                    traces[p].append(r)
                    if p==(0,1,2):per_case.append(dict(system=system,kind=kind,**r))
            panels={}
            for p,records in traces.items():
                key="".join(map(str,p))
                ps={"both":records,**{repo:[r for r in records if r["repo"]==repo] for repo in sorted({r["repo"] for r in records})}}
                panels[key]={repo:summarize(rows,key==ORIGINAL) for repo,rows in ps.items()}
            results[system][kind]=panels[ORIGINAL]
            sensitivity[system,kind]=panels
    all_perms={s:{k:sensitivity[s,k] for k in KINDS} for s in SYSTEMS}
    return results,all_perms,per_case


def run(verify):
    data=source_data()
    facts=previous.load(HERE/"token_projection.json.gz") if verify else project(data[0],data[3])
    previous.save(HERE/"token_projection.json.gz",facts,verify)
    results,orders,rows=audit(facts,data)
    previous.save(HERE/"results.json.gz",dict(upstream_sha256=RUN_SHA,canonical=results,orders=orders,cases=rows),verify)
    for s in SYSTEMS:
        for k in KINDS:
            row=results[s][k]["both"]
            print(s,k,row["skip_attempts"],"/",row["attempts"],"input",row["input"],"output",row["output"],
                  "set changes",{m:c["changed"] for m,c in row["metrics"].items()})
    print("Verified 696 task/system/scope/permutation majority answers.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true",help="verify the local projections without network")
    run(cli.parse_args().verify)
