"""Score immutable causal forecasts. Needs no access to the benchmark or any user message."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import random

import numpy as np
from replay import HERE, MODES, load, pack

def paired(rows):
    projects=sorted({r["repo"] for r in rows})
    groups={p:[r for r in rows if r["repo"]==p] for p in projects}
    sizes=np.array([len(groups[p]) for p in projects],dtype=np.int64)
    rng=random.Random(74029)
    indices=np.array([rng.choices(range(len(projects)),k=len(projects)) for _ in range(20000)],dtype=np.int16)
    denominator=sizes[indices].sum(axis=1)
    output={}
    for baseline in (m for m in MODES if m!="diverse2"):
        metrics={}
        for i,k in enumerate(("hit1","hit3","mrr3")):
            d=lambda row:row["m"]["diverse2"][i]-row["m"][baseline][i]
            flat=[d(row) for row in rows]
            ts=np.array([sum(d(row) for row in groups[p]) for p in projects],dtype=np.float64)
            bootstrap=ts[indices].sum(axis=1)/denominator
            metrics[k]={"delta":sum(flat)/len(rows),"ci95":np.quantile(bootstrap,[.025,.975]).tolist(),
                        "wins":sum(x>0 for x in flat),"losses":sum(x<0 for x in flat),"ties":sum(x==0 for x in flat)}
        output[baseline]=metrics
    return output
def panel(rows):
    n=len(rows);out={}
    for m in MODES:
        h1,h3,rr=zip(*(r["m"][m] for r in rows))
        out[m]=dict(hit1=sum(h1),hit3=sum(h3),mrr3=sum(rr)/n)
    return dict(n=n,projects=len({r["repo"] for r in rows}),empty_pool=sum(not r["pool"] for r in rows),
                oracle_hit_after_known=sum(r["known"]>0 for r in rows),changed_order=sum(r["changed_order"] for r in rows),
                changed_set=sum(r["changed_set"] for r in rows),policy=out)
def compute():
    pred=load("predictions.json.gz");feedback=load("feedback.json.gz");ledger=load("ledger.json.gz");storage=load("storage.json.gz")
    assert pred["modes"]==list(MODES)
    counts=Counter(x[2] for x in ledger);ledger_map={iid:(repo,state) for repo,iid,state in ledger}
    assert len(ledger_map)==len(ledger)==1937
    assert len(pred["rows"])==len(feedback)==1896
    rows=[];chain="0"*64;last=defaultdict(int)
    for rec,label in zip(pred["rows"],feedback,strict=True):
        chain=sha256(bytes.fromhex(chain)+pack(rec)).hexdigest()
        repo,iid,wordhash,num_paths,rankings,cost=rec
        assert iid==label[0] and ledger_map[iid][0]==repo
        num=int(iid.rsplit("-",1)[1]);assert num>last[repo];last[repo]=num
        gold=set(label[1]);known=label[2];assert 0<=known<=min(len(gold),num_paths)
        assert bool(gold)==(ledger_map[iid][1]=="submitted") and len(gold)==len(label[1])
        metric={}
        for mode,ranking,c in zip(MODES,rankings,cost,strict=True):
            assert len(ranking)==len(set(ranking))==min(3,num_paths)
            assert c[1]<=80*c[0] and c[2]<=c[0] and c[3]<=c[1]
            if mode=="frequency":assert c==[0,0,0,0]
            if mode=="last1":assert c[0]==num_paths
            if mode in ("fifo2","diverse2"):assert num_paths<=c[0]<=2*num_paths
            which=next((j for j,x in enumerate(ranking,1) if x in gold),0)
            metric[mode]=[int(which==1),int(which>0),(1/which if which else 0)]
        assert cost[2][0]==cost[3][0]
        rows.append(dict(repo=repo,iid=iid,m=metric,observed=bool(gold),pool=num_paths,known=known,cost=cost,
                         changed_set=set(rankings[2])!=set(rankings[3]),changed_order=rankings[2]!=rankings[3]))
    assert chain==pred["chain"]
    main=[r for r in rows if r["observed"]]
    result=dict(meta=dict(primary="diverse2 vs fifo2; Hit@3",chain=chain,source_history=len(ledger),
                          statuses=dict(counts),replicates=20000,cluster_unit="repo",seed=74029,
                          costs=["stored references","replicated text tokens","distinct source texts per repo","tokens after text interning per repo"]),
                primary_panel=panel(main),all_predictions=panel(rows),primary_contrasts=paired(main))
    budgets={}
    for j,m in enumerate(MODES):
        ca=np.array([r["cost"][j] for r in rows],dtype=np.int64)
        end=np.array([v["policies"][j] for v in storage.values()],dtype=np.int64)
        budgets[m]=dict(cumulative_logical_query_reads=ca.sum(axis=0).tolist(),
                        final_across_projects=end.sum(axis=0).tolist(),
                        peak_per_project=end.max(axis=0).tolist())
    # Online counts cannot decrease for per-path cards, but token and unique-text
    # maxima can occur at intermediate requests. Include the last update of each repo.
    for j,m in enumerate(MODES):
        all_counts=[r["cost"][j] for r in rows]+[v["policies"][j] for v in storage.values()]
        budgets[m]["peak_per_project"]=np.max(all_counts,axis=0).tolist()
    result["budgets"]=budgets
    result["final_paths_across_repos"]=sum(v["paths"] for v in storage.values())
    result["per_repo"]={r:panel([x for x in main if x["repo"]==r]) for r in sorted({x["repo"] for x in main})}
    result["artifacts_sha256"]={name:sha256((HERE/name).read_bytes()).hexdigest() for name in
        ("PROTOCOL_RU.md","replay.py","predictions.json.gz","feedback.json.gz","ledger.json.gz","storage.json.gz")}
    return result
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true");args=parser.parse_args()
    out=compute()
    raw=(json.dumps(out,ensure_ascii=True,indent=2,sort_keys=True)+"\n").encode()
    file=Path(__file__).with_name("results.json")
    if args.verify:assert file.read_bytes()==raw
    else:file.write_bytes(raw)
    print(json.dumps({key:out[key] for key in ["primary_panel","all_predictions","primary_contrasts","budgets","final_paths_across_repos"]},indent=2))
