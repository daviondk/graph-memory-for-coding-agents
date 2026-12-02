"""Evaluate nine frozen rankers, with conditional cost-matched controls and a paired task bootstrap."""
import argparse
from collections import defaultdict
import gzip
import json
from math import isclose
from pathlib import Path
import random
from statistics import mean
import sys

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent))
from forecast import EXT, canonical, ranking_records, read_json, verified_rows
from study import distribute, evaluate

PRIMARY=("agentless","cosil","rrl")
SEED=78042


def load_data():
    raw=verified_rows(ROOT,"rankings.jsonl.gz","sources.json","ranking_jsonl_sha256")
    _,loc=ranking_records()
    files={(r["method"],r["id"],r["run"]):r["files"] for r in raw}
    files.update({("locagent",r["id"],r["run"]):r["files"] for r in loc})
    pred=verified_rows(ROOT,"predictions.jsonl.gz","prediction_manifest.json","prediction_jsonl_sha256")
    labels={r["id"]:set(r["gold"]) for r in verified_rows(EXT,"labels.jsonl.gz","label_manifest.json","projection_sha256") if r["gold"]}
    rows=[]
    for r in pred:
        key=r["id"]
        if key not in labels:
            continue
        paths=files[r["method"],key,r["run"]]
        base=set(paths[:3])
        gold=labels[key]
        rows.append({**r,"split":"TRANSFER","g":len(gold),"base":len(base),"base_tp":len(base&gold),
                     "hit":int(len(paths)>=4 and paths[3] in gold)})
    return rows,files,labels


def strata_key(r,conditional):
    return (r["repo"],r["run"],r["pop"],r["local"]) if conditional else (r["repo"],r["run"])


def allocation(part,method):
    if method in ("TOP3","TOP4","EDGE"):
        return [float(r["n"]>=4 and (method=="TOP4" or method=="EDGE" and r["edge"])) for r in part], {}
    groups=defaultdict(list)
    for i,r in enumerate(part):
        if r["n"]>=4:
            groups[strata_key(r,method=="MATCH")].append(i)
    p=[0.]*len(part)
    exchange=[]
    for block in groups.values():
        sub=[part[i] for i in block]
        k=sum(r["edge"] for r in sub)
        local=distribute(sub, "LENGTH" if method=="LENGTH" else "RANDOM", k)
        assert isclose(sum(local),k,abs_tol=1e-12)
        for i,v in zip(block,local):
            p[i]=v
        if 0<k<len(sub):
            exchange.extend(block)
    info={"exchangeable_episodes":len(exchange),"exchangeable_tasks":len({part[i]["id"] for i in exchange}),
          "exchangeable_chosen":sum(part[i]["edge"] for i in exchange),"exchangeable_hits":sum(part[i]["hit"] for i in exchange)}
    return p,info


def summary(part):
    scores={}
    probs={}
    for m in ("TOP3","TOP4","EDGE","RANDOM","MATCH","LENGTH"):
        values,info=allocation(part,m)
        probs[m]=values
        scores[m]=evaluate(part,values)|info
    for m in ("MATCH","LENGTH","RANDOM"):
        assert all(isclose(a["slots"],b["slots"]) for a,b in zip(scores[m]["by_run"],scores["EDGE"]["by_run"]))
    return scores,probs


def resample(part,names):
    index={(m,k):3*i+k-1 for i,m in enumerate(names) for k in (1,2,3)}
    dims=len(index)
    group=defaultdict(lambda:defaultdict(dict))
    for r in part:
        idx=index[r["method"],r["run"]]
        key=(2*int(r["pop"])+int(r["local"])) if r["n"]>=4 else -1
        e=int(r["edge"])
        group[r["repo"]][r["id"]][idx]=(idx,key,e,r["hit"],r["base"]+r["g"]+e)
    cases=[[tuple(obs[i] for i in range(dims)) for obs in g.values()] for g in group.values()]
    def delta(sample):
        residuals=[0.]*dims
        denominators=[0]*dims
        for repo in sample:
            buckets=[[[0,0,0] for _ in range(4)] for _ in range(dims)]
            for task in repo:
                for idx,key,chosen,hit,den in task:
                    denominators[idx]+=den
                    residuals[idx]+=chosen*hit
                    if key>=0:
                        cell=buckets[idx][key]
                        cell[0]+=1
                        cell[1]+=chosen
                        cell[2]+=hit
            for idx,cells in enumerate(buckets):
                residuals[idx]-=sum(k*h/n for n,k,h in cells if n)
        return mean(2*n/d for n,d in zip(residuals,denominators))
    rng=random.Random(SEED)
    values=sorted(delta([rng.choices(repo,k=len(repo)) for repo in cases]) for _ in range(10_000))
    return {"delta":delta(cases),"percentile95":[values[249],values[9749]],"seed":SEED,"reps":len(values)}


def run(verify,check_author):
    rows,files,labels=load_data()
    results={}
    paired=[]
    for order in ("forward","reverse"):
        rsum={}
        for m in (*PRIMARY,"locagent"):
            part=[r for r in rows if r["order"]==order and r["method"]==m]
            scores,probs=summary(part)
            same4=identical=0
            for key in labels:
                paths=[files[m,key,k] for k in (1,2,3)]
                identical+=int(all(p==paths[0] for p in paths))
                fourths={p[3] if len(p)>=4 else None for p in paths}
                same4+=int(len(fourths)==1)
            rsum[m]={"scores":scores,"tasks":len(labels),"episodes":len(part),
                     "tasks_with_edge":len({r["id"] for r in part if r["edge"]}),
                     "eligible_fourths":sum(r["n"]>=4 for r in part),
                     "all_three_lists_identical":identical,"all_three_fourths_identical_including_none":same4}
            for i,r in enumerate(part):
                paired.append({k:r[k] for k in ("method","order","repo","id","run","n","g","base","base_tp","hit")} |
                              {"p":{k:v[i] for k,v in probs.items()}})
            if verify and m=="locagent":
                prior=read_json(ROOT.parent/"results.json")["TRANSFER" if order=="forward" else "TRANSFER_REVERSE"]["methods"]
                for policy in ("TOP3","TOP4","EDGE"):
                    assert isclose(scores[policy]["mean_F1"],prior[policy]["mean_F1"])
        results[order]=rsum
    for order,r in list(results.items()):
        results[order+"_pooled"]={
            policy:{metric:mean(r[m]["scores"][policy][metric] for m in PRIMARY)
                    for metric in ("mean_F1","mean_P","mean_R")}
            | {metric:sum(r[m]["scores"][policy][metric] for m in PRIMARY)
               for metric in ("slots","fourths","fourth_hits","covered","TP")}
            for policy in ("TOP3","TOP4","EDGE","MATCH","RANDOM","LENGTH")}
    ci=resample([r for r in rows if r["method"] in PRIMARY and r["order"]=="forward"],PRIMARY)
    actual=results["forward_pooled"]["EDGE"]["mean_F1"]-results["forward_pooled"]["MATCH"]["mean_F1"]
    assert isclose(ci["delta"],actual,abs_tol=1e-12)
    results["primary"]=ci
    if check_author:
        sys.path.insert(0,str(EXT))
        from score_edges import official
        micro=official()
        for m in (*PRIMARY,"locagent"):
            for name in ("TOP3","TOP4","EDGE"):
                recs=results["forward"][m]["scores"][name]["by_run"]
                for k,rec in enumerate(recs,1):
                    part=[r for r in rows if (r["method"],r["run"],r["order"])==(m,k,"forward")]
                    p,_=allocation(part,name)
                    proposals={r["id"]:files[m,r["id"],k][:3+int(chosen)] for r,chosen in zip(part,p)}
                    truth=micro(proposals,labels)
                    assert all(isclose(rec[x],truth[x]) for x in ("TP","FP","FN","P","R","F1"))
        print("Verified 36 external deterministic metric records with the pinned author scorer.")
    if verify:
        assert results==read_json(ROOT/"results.json")
        assert canonical(paired)==gzip.decompress((ROOT/"paired.jsonl.gz").read_bytes())
        print("Verified",len(paired),"paired outcomes and",ci["reps"],"resamples.")
    else:
        (ROOT/"results.json").write_text(json.dumps(results,indent=2,sort_keys=True)+"\n",encoding="utf-8")
        (ROOT/"paired.jsonl.gz").write_bytes(gzip.compress(canonical(paired),mtime=0))
        print("Primary comparison",ci)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    p.add_argument("--upstream",action="store_true")
    args=p.parse_args()
    run(args.verify,args.upstream)
