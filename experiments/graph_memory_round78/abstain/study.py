"""Score immutable ranked hand-offs, variable-depth reads and exact matched-budget controls."""
from collections import defaultdict
import argparse
import gzip
import json
from itertools import combinations
from math import comb, isclose
import random
from statistics import mean

from forecast import HERE, DEV, EXT, MODELS, canonical, labels_dev, ranking_records, read_json, verified_rows

POLICIES = ("TOP3","TOP4","EDGE",*MODELS)
BOOT_SEED = 78041


def decisions(row):
    yes = row["n"] >= 4
    return {"TOP3":False,"TOP4":yes,"EDGE":yes and row["degree"]>0,
            **{name:name in row["choose"] for name in MODELS}}


def labeled():
    pred = verified_rows(HERE,"predictions.jsonl.gz","prediction_manifest.json","prediction_jsonl_sha256")
    src,dst=ranking_records()
    files = {("DEV",r["id"],r["run"]):r["files"] for r in src}
    files.update({("TRANSFER",r["id"],r["run"]):r["files"] for r in dst})
    y = labels_dev()
    raw = verified_rows(EXT,"labels.jsonl.gz","label_manifest.json","projection_sha256")
    e = {r["id"]:set(r["gold"]) for r in raw if r["gold"]}
    rows = []
    for p in pred:
        key = p["id"]
        target = (y if p["split"]=="DEV" else e).get(key)
        if not target:
            continue
        paths = files[p["split"].removesuffix("_REVERSE"),key,p["run"]]
        base = set(paths[:3])
        rows.append({**p,"g":len(target),"base":len(base),"base_tp":len(base&target),
                     "hit":int(len(paths)>=4 and paths[3] in target)})
    return rows,files,y,e


def distribute(rows, score, quota):
    """Inclusion probability for each item when boundary ties are permuted uniformly."""
    values = [0.]*len(rows)
    groups = defaultdict(list)
    for i,r in enumerate(rows):
        if r["n"]>=4:
            groups[r["scores"][score] if score != "RANDOM" else 0].append(i)
    for level in sorted(groups,reverse=True):
        tied = groups[level]
        used = min(quota,len(tied))
        if not used:
            break
        for i in tied:
            values[i] = used/len(tied)
        quota -= used
    assert quota == 0
    return values


def methods(rows):
    out={m:[float(decisions(r)[m]) for r in rows] for m in POLICIES}
    parts=defaultdict(list)
    for i, r in enumerate(rows):
        parts[r["repo"],r["run"]].append(i)
    for qname in ("MATCH","HALF"):
        for score in ("RANDOM",*MODELS):
            result=[0.]*len(rows)
            for indexes in parts.values():
                subset=[rows[i] for i in indexes]
                k=sum(decisions(r)["GRAPH"] for r in subset) if qname=="MATCH" else sum(r["n"]>=4 for r in subset)//2
                prob=distribute(subset,score,k)
                assert isclose(sum(prob), k,abs_tol=1e-10)
                for i,p in zip(indexes,prob):
                    result[i]=p
            out[qname+"_"+score]=result
    return out


def evaluate(rows, values):
    parts=defaultdict(list)
    for r,p in zip(rows,values):
        assert 0<=p<=1 and (r["n"]>=4 or p==0)
        parts[r["run"]].append((r,p))
    by_run=[]
    for run, part in sorted(parts.items()):
        tp=sum(r["base_tp"]+p*r["hit"] for r,p in part)
        slots=sum(r["base"]+p for r,p in part)
        g=sum(r["g"] for r,p in part)
        full=sum(int(r["base_tp"]==r["g"]) + p*int(r["hit"] and r["base_tp"]+1==r["g"]) for r,p in part)
        loc_recall=mean((r["base_tp"]+p*r["hit"])/min(5,r["g"]) for r,p in part)
        by_run.append({"run":run,"tasks":len(part),"P":tp/slots if slots else 0.,"R":tp/g,
                       "F1":2*tp/(slots+g),"TP":tp,"FP":slots-tp,"FN":g-tp,"covered":full,"slots":slots,
                       "fourths":sum(p for _,p in part),"fourth_hits":sum(p*r["hit"] for r,p in part),
                       **({"LocAgent_Recall_at_5":loc_recall} if rows[0]["split"]=="DEV" else {})})
    return {"by_run":by_run,"mean_F1":mean(v["F1"] for v in by_run),"mean_P":mean(v["P"] for v in by_run),
            "mean_R":mean(v["R"] for v in by_run),"slots":sum(v["slots"] for v in by_run),
            "TP":sum(v["TP"] for v in by_run),"covered":sum(v["covered"] for v in by_run),
            "fourths":sum(v["fourths"] for v in by_run),"fourth_hits":sum(v["fourth_hits"] for v in by_run)}


def table(rows):
    return {m:evaluate(rows,values) for m,values in methods(rows).items()}


def bootstrap(rows):
    order = defaultdict(lambda:defaultdict(dict))
    for r in rows:
        order[r["repo"]][r["id"]][r["run"]] = r
    sources = [[[case[k] for k in (1,2,3)] for case in repo.values()] for repo in order.values()]
    # Only three length groups are possible; accumulate them in score order for each resampled stratum.
    levels = sorted({r["scores"]["LENGTH"] for r in rows if r["n"]>=4},reverse=True)
    label = {s:i for i,s in enumerate(levels)}
    compact = []
    for repo in sources:
        compact.append([[(int("GRAPH" in r["choose"]),r["hit"],r["base"]+r["g"],
                          label[r["scores"]["LENGTH"]] if r["n"]>=4 else -1) for r in runs] for runs in repo])
    def delta(samples):
        numer = [0.,0.,0.]
        den = [0,0,0]
        for repo in samples:
            buckets = [[[0,0] for _ in levels] for _ in range(3)]
            quotas = [0,0,0]
            for case in repo:
                for run,(chosen,hit,d,lev) in enumerate(case):
                    quotas[run] += chosen
                    den[run] += d+chosen
                    numer[run] += chosen*hit
                    if lev >= 0:
                        buckets[run][lev][0] += 1
                        buckets[run][lev][1] += hit
            for run,(quota,groups) in enumerate(zip(quotas,buckets)):
                for n,h in groups:
                    if not n:
                        continue
                    keep=min(n,quota)
                    numer[run] -= keep*h/n
                    quota -= keep
                    if quota==0:
                        break
                assert not quota
        return mean(2*n/d for n,d in zip(numer,den))
    rng=random.Random(BOOT_SEED)
    values=sorted(delta([rng.choices(repo,k=len(repo)) for repo in compact]) for _ in range(10_000))
    return {"delta":delta(compact),"percentile95":[values[249],values[9749]],"replicates":len(values),"seed":BOOT_SEED}


def quota_check():
    """Enumerate all tied allocations on small known examples, including a partial boundary."""
    tiny=[{"n":4,"scores":{"LENGTH":s}} for s in (0.9,0.5,0.5,0.5,0.2)]
    for k in range(6):
        actual=distribute(tiny,"LENGTH",k)
        alloc=list(combinations(range(5),k))
        scores=[sum(tiny[i]["scores"]["LENGTH"] for i in a) for a in alloc]
        best=[a for a,s in zip(alloc,scores) if isclose(s,max(scores))]
        assert all(isclose(p,sum(i in a for a in best)/len(best)) for i,p in enumerate(actual))
        assert comb(5,k)==len(alloc)


def run(verify,check_upstream):
    quota_check()
    rows,files,ygold,egold = labeled()
    results={}
    paired=[]
    for split in ("DEV","TRANSFER","TRANSFER_REVERSE"):
        part=[r for r in rows if r["split"]==split]
        t=table(part)
        results[split]={"eligible_tasks":len({r["id"] for r in part}),"episodes":len(part),
                        "projects":len({r["repo"] for r in part}),
                        "available_fourths":sum(r["n"]>=4 for r in part),"methods":t}
        assert isclose(t["GRAPH"]["mean_F1"],t["MATCH_GRAPH"]["mean_F1"])
        for m,expected in (("MATCH",t["GRAPH"]["slots"]), ("HALF",t["HALF_RANDOM"]["slots"])):
            assert all(isclose(t[m+"_"+name]["slots"],expected) for name in (*MODELS,"RANDOM"))
        per_project={}
        for repo in sorted({r["repo"] for r in part}):
            subset=[r for r in part if r["repo"]==repo]
            tt=table(subset)
            per_project[repo]={"episodes":len(subset),"rows_with_fourth":sum(r["n"]>=4 for r in subset),
                               "methods":{k:{s:v[s] for s in ("mean_F1","fourths","fourth_hits")} for k,v in tt.items()}}
        results[split]["by_project"]=per_project
        allocations=methods(part)
        for i,r in enumerate(part):
            paired.append({k:r[k] for k in ("split","repo","id","run","n","g","base","base_tp","hit")} |
                          {"inclusion":{m:p[i] for m,p in allocations.items()}})
    part=[r for r in rows if r["split"]=="TRANSFER"]
    t=results["TRANSFER"]["methods"]
    ci=bootstrap(part)
    assert isclose(ci["delta"], t["GRAPH"]["mean_F1"]-t["MATCH_LENGTH"]["mean_F1"], abs_tol=1e-12)
    results["primary"]=ci
    prior=read_json(EXT.parent/"reader/results.json")["layouts"]["A"]["metrics"]["BASE4"]["by_run"]
    assert all(all(isclose(b[k],ours[k],abs_tol=1e-12) for k in ("TP","FP","FN","P","R","F1"))
               for b,ours in zip(prior,t["TOP4"]["by_run"]))
    if check_upstream:
        import sys
        sys.path.insert(0,str(EXT))
        from score_edges import official
        micro=official()
        for method in POLICIES:
            for run_id, ours in enumerate(t[method]["by_run"],1):
                proposals={r["id"]:files["TRANSFER",r["id"],r["run"]][:3+decisions(r)[method]]
                           for r in part if r["run"]==run_id}
                truth=micro(proposals,egold)
                assert all(isclose(ours[k],truth[k],abs_tol=1e-12) for k in ("TP","FP","FN","P","R","F1"))
        print("Checked all 21 external deterministic metric records with the pinned authors' code.")
    if verify:
        assert results==read_json(HERE/"results.json")
        assert canonical(paired)==gzip.decompress((HERE/"paired.jsonl.gz").read_bytes())
        print("Verified",len(paired),"paired rows,",ci["replicates"],"resamples.")
    else:
        (HERE/"results.json").write_text(json.dumps(results,indent=2,sort_keys=True)+"\n",encoding="utf-8")
        (HERE/"paired.jsonl.gz").write_bytes(gzip.compress(canonical(paired),mtime=0))
        print("Primary",ci)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    p.add_argument("--upstream",action="store_true",help="also fetch and hash-check the official scalar scorer")
    args=p.parse_args()
    run(args.verify,args.upstream)
