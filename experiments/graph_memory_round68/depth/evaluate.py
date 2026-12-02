"""Evaluate the previously frozen depth permutations on untruncated publisher predictions."""
import argparse
import ast
from collections import defaultdict
from functools import lru_cache
from importlib.util import module_from_spec,spec_from_file_location
import random
from statistics import mean
import numpy as np
from forecast import HERE,CAL,sha
from prepare_dev import EXP,dev,read,write

PROPOSED="prefix_learned_graph"
SIMPLE=("prefix_native","prefix_history","prefix_path","prefix_path_history")

def loaders():
    spec=spec_from_file_location("published",EXP/"graph_memory_round67/admission/grade.py")
    rel=module_from_spec(spec)
    spec.loader.exec_module(rel)
    path=rel.CODECACHE/"baseline.py"
    assert sha(path)=="5a82f9a087eb90f9ada2ad6b6047fe8b9781b013749f3d176b1cbdbe7b7f05d1"
    funcs=[u for u in ast.parse(path.read_bytes()).body
           if isinstance(u,ast.FunctionDef) and u.name in ("recall_at","reciprocal_rank")]
    scope={}
    exec(compile(ast.Module(funcs,type_ignores=[]),"official","exec"),scope)
    return rel,scope

@lru_cache(maxsize=1)
def draws(n):
    rng=random.Random(681809)
    return np.array([rng.choices(range(n),k=n) for _ in range(10000)])

def contrast(rows,reference):
    by_repo=defaultdict(list)
    for row in rows.values():
        delta=row["scores"][PROPOSED]["Recall@10"]-row["scores"][reference]["Recall@10"]
        by_repo[row["repo"]].append(delta)
    groups=[by_repo[k] for k in sorted(by_repo)]
    counts=np.array(list(map(len,groups)));sums=np.array(list(map(sum,groups)))
    selected=draws(len(groups))
    query_ci=np.sort(sums[selected].sum(axis=1)/counts[selected].sum(axis=1))[[249,9749]].tolist()
    repo_ci=np.sort((sums/counts)[selected].mean(axis=1))[[249,9749]].tolist()
    ds=[v for g in groups for v in g]
    return dict(delta=mean(ds),ci95=query_ci,repo_delta=mean(map(mean,groups)),repo_ci95=repo_ci,
                wins=sum(d>1e-12 for d in ds),losses=sum(d< -1e-12 for d in ds),ties=sum(abs(d)<=1e-12 for d in ds))

def summarize(rows):
    sample=next(iter(rows.values()))["scores"]
    metrics={m:{k:mean(r["scores"][m][k] for r in rows.values()) for k in scores} for m,scores in sample.items()}
    paired={m:contrast(rows,m) for m in sample if m!=PROPOSED}
    best=max(metrics[m]["Recall@10"] for m in SIMPLE)
    best_names=[m for m in SIMPLE if metrics[m]["Recall@10"]==best]
    return dict(n=len(rows),repositories=len({r["repo"] for r in rows.values()}),mean=metrics,paired=paired,
                strongest_observed_simple=best_names)

def main(verify):
    rel,official=loaders()
    seal=read(HERE/"seal.json")["sha256"]
    assert sha(HERE/"ranks.json.gz")==seal["depth/ranks.json.gz"]
    predictions=read(HERE/"ranks.json.gz")
    canonical=read(EXP/"graph_memory_round63/codenib/source_audit/canonical.json.gz")
    earlier=read(CAL/"per-query.json.gz")
    records={};summary={}
    for system,panel in predictions.items():
        rows={};nchecks=0
        truth=read(rel.R64/(system+"-truth.json.gz")) if system.startswith("base") else None
        for obs in rel.original(system):
            q=obs["sample_id"]
            if q not in panel:
                assert dev(q)
                continue
            assert not dev(q)
            y=canonical[q];paths=obs["ranked_files"];gold=set(y["gold_files"])
            assert (obs["repo"],obs["base_commit"])==(y["repo"],y["base"])
            assert panel[q]["repo"]==y["repo"] and len(paths)==len(set(paths))
            if truth is None:
                assert set(obs["gold_files"])==gold
            scores={}
            for method,order in panel[q]["orders"].items():
                ranking=[paths[i] for i in order]+paths[20:]
                val={f"Recall@{k}":official["recall_at"](gold,ranking,k) for k in (5,10,20)}
                val.update({"MRR":official["reciprocal_rank"](gold,ranking),"Hit@5":int(bool(gold.intersection(ranking[:5])))})
                assert val==rel.score(ranking,gold)
                if method in earlier[system][q]["scores"]:
                    assert val==earlier[system][q]["scores"][method]
                scores[method]=val
            pub=obs["metrics"] if truth is None else truth[q]["official"]
            for k,v in scores["native"].items():
                if k in pub:
                    assert abs(v-pub[k])<=1e-6
                    nchecks+=1
            assert all(scores[m]["Recall@5"]==scores["path_history"]["Recall@5"] for m in scores if m.startswith("prefix_"))
            assert len({v["Recall@20"] for v in scores.values()})==1
            rows[q]=dict(repo=y["repo"],scores=scores)
        assert len(rows)==181 and set(rows)==set(panel)
        records[system]=rows
        summary[system]=summarize(rows)
        summary[system]["published_metric_checks"]=nchecks
    triple={}
    for q,r in records["oko1"].items():
        triple[q]=dict(repo=r["repo"],scores={m:{k:mean(records[tag][q]["scores"][m][k]
                          for tag in ("oko1","oko2","oko3")) for k in ms} for m,ms in r["scores"].items()})
    summary["oko_mean"]=summarize(triple)
    for name,obj in (("results.json",summary),("per-query.json.gz",records)):
        dst=HERE/name
        if verify:
            assert read(dst)==obj
        else:
            write(dst,obj)
    for system in ("base4","base06","oko_mean"):
        s=summary[system]
        print(system,s["mean"][PROPOSED],s["paired"]["prefix_learned_path"],
              s["strongest_observed_simple"],s["paired"][s["strongest_observed_simple"][0]])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
