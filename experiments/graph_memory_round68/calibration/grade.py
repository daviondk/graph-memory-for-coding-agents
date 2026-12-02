"""Only after rank publication, score all held-out tasks using official complete-list functions."""
import argparse
import ast
from collections import Counter,defaultdict
from hashlib import sha256
import importlib.util
import random
from statistics import mean
from prepare_dev import HERE,EXP,dev,read,write

def load_release():
    path=EXP/"graph_memory_round67/admission/grade.py"
    spec=importlib.util.spec_from_file_location("public_release",path)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod

def paired(rows,other):
    groups=defaultdict(list)
    for r in rows.values():
        groups[r["repo"]].append(r["scores"]["learned_graph"]["Recall@5"]-r["scores"][other]["Recall@5"])
    gs=[groups[r] for r in sorted(groups)];sums=list(map(sum,gs));sizes=list(map(len,gs));means=list(map(mean,gs));n=len(gs)
    rng=random.Random(681809);qt=[];rt=[]
    for _ in range(10000):
        ix=rng.choices(range(n),k=n)
        qt.append(sum(sums[i] for i in ix)/sum(sizes[i] for i in ix));rt.append(sum(means[i] for i in ix)/n)
    qt.sort();rt.sort()
    ds=[v for g in gs for v in g];eps=1e-12
    return dict(delta=mean(ds),repo_cluster_ci95=[qt[249],qt[9749]],equal_repo=mean(means),equal_repo_ci95=[rt[249],rt[9749]],
                wins=sum(d>eps for d in ds),losses=sum(d< -eps for d in ds),ties=sum(abs(d)<=eps for d in ds))

def summarize(rows):
    sample=next(iter(rows.values()))["scores"];mset=list(sample);kset=list(next(iter(sample.values())))
    means={m:{k:mean(r["scores"][m][k] for r in rows.values()) for k in kset} for m in mset}
    contrasts={m:paired(rows,m) for m in ("learned_path","learned_placebo","native","path_history")}
    return dict(means=means,contrasts=contrasts)

def main(verify):
    rel=load_release();canonical=read(EXP/"graph_memory_round63/codenib/source_audit/canonical.json.gz")
    record=read(HERE/"seal.json");p=HERE/"ranks.json.gz"
    assert record["sha256"][p.relative_to(EXP).as_posix()]==sha256(p.read_bytes()).hexdigest()
    panels=read(p);cases={};results={}
    raw=(rel.CODECACHE/"baseline.py").read_bytes()
    assert sha256(raw).hexdigest()=="5a82f9a087eb90f9ada2ad6b6047fe8b9781b013749f3d176b1cbdbe7b7f05d1"
    funcs=[u for u in ast.parse(raw).body if isinstance(u,ast.FunctionDef) and u.name in ("recall_at","reciprocal_rank")]
    scope={};exec(compile(ast.Module(funcs,type_ignores=[]),"official","exec"),scope)
    for tag,pred in panels.items():
        rows={};official=0
        truth=read(rel.R64/(tag+"-truth.json.gz")) if tag.startswith("base") else None
        for obs in rel.original(tag):
            q=obs["sample_id"]
            if q not in pred:
                assert dev(q)
                continue
            assert not dev(q)
            r=pred[q];gold=set(canonical[q]["gold_files"]);files=obs["ranked_files"]
            assert (obs["repo"],obs["base_commit"])==(canonical[q]["repo"],canonical[q]["base"])
            if truth is None:
                assert set(obs["gold_files"])==gold
            scores={}
            for method,order in r["orders"].items():
                ranking=[files[i] for i in order]+files[20:]
                val={f"Recall@{k}":scope["recall_at"](gold,ranking,k) for k in (5,10,20)}
                val.update({"Hit@5":int(bool(gold.intersection(ranking[:5]))),"MRR":scope["reciprocal_rank"](gold,ranking)})
                assert val==rel.score(ranking,gold);scores[method]=val
            pub=obs["metrics"] if truth is None else truth[q]["official"]
            for k,v in scores["native"].items():
                if k in pub:
                    assert abs(v-pub[k])<=1e-6
                    official+=1
            assert len({v["Recall@20"] for v in scores.values()})==1
            rows[q]=dict(repo=r["repo"],kind=r["kind"],scores=scores,has_graph=r["positive_history"],
                         no_positive_in_pool=not bool(gold.intersection(files[:20])),
                         changed_top5=set(r["orders"]["learned_graph"][:5])!=set(r["orders"]["learned_path"][:5]))
        assert set(rows)==set(pred) and len(rows)==181
        cases[tag]=rows;results[tag]=summarize(rows)
        cov=Counter()
        for row in rows.values():
            cov.update({k:int(row[k]) for k in ("has_graph","no_positive_in_pool","changed_top5")})
        results[tag].update(official_checks=official,coverage=dict(cov))
    combo={}
    for q,r in cases["oko1"].items():
        combo[q]=dict(repo=r["repo"],scores={m:{k:mean(cases[t][q]["scores"][m][k] for t in ("oko1","oko2","oko3"))
                           for k in vals} for m,vals in r["scores"].items()})
    results["oko_mean"]=summarize(combo)
    W=read(HERE/"weights.json.gz")["folds"]
    rosters=[r["training"] for r in W.values()]
    results["training"]=dict(test_repos=len(W),dev=164,eligible_range=[min(len(r["eligible"]) for r in rosters),max(len(r["eligible"]) for r in rosters)],
        usable_range=[min(len(r["fitted"]) for r in rosters),max(len(r["fitted"]) for r in rosters)],
        pair_range=[min(r["learned_graph"]["stats"]["pair_count"] for r in W.values()),max(r["learned_graph"]["stats"]["pair_count"] for r in W.values())],
        missing_positive_range=[min(sum(v=="no_mobile_positive" for v in r["excluded"].values()) for r in rosters),max(sum(v=="no_mobile_positive" for v in r["excluded"].values()) for r in rosters)],
        max_abs_grad=max(r[m]["stats"]["max_abs_grad"] for r in W.values() for m in ("learned_graph","learned_path","learned_placebo")))
    for name,obj in (("results.json",results),("per-query.json.gz",cases)):
        p=HERE/name
        if verify:
            assert read(p)==obj,name
        else:
            write(p,obj)
    print(results["training"])
    for tag in (*sorted(panels),"oko_mean"):
        print(tag,{m:round(v["Recall@5"],6) for m,v in results[tag]["means"].items()},results[tag]["contrasts"]["learned_path"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
