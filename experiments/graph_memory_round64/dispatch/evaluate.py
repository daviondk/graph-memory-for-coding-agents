"""Evaluate the sealed native permutations, with paired bootstrap over repositories."""
import argparse
from collections import defaultdict
from functools import lru_cache
from math import floor
from pathlib import Path
import random
from statistics import mean

from predict import BASE, HERE, R63, METHODS, SOURCES, digest, published, read, write
from rank_codenib import RECEIPT, RECEIPT_SHA, checked_source

METRICS = ("Recall@1","Recall@5","Recall@10","Recall@20","Hit@5","MRR")
NATIVE = ("Recall@5","Recall@10","Recall@20","MRR")


def collect(tag, cache):
    canonical = read(R63/"codenib"/"source_audit"/"canonical.json.gz")
    report = checked_source(cache,RECEIPT,RECEIPT_SHA)
    offsets = {q:i for i,q in enumerate(report["case_order"])}
    model = report["cases"][SOURCES[tag][2]]
    tasks = read(HERE/(tag+"-inputs.json.gz"))
    observed = {}
    for item in published(tag,cache):
        q = item["sample_id"]
        gold = set(canonical[q]["gold_files"])
        files = item["ranked_files"]
        assert files[:20]==tasks[q]["paths"] and len(files)==model["ranking_depth"][offsets[q]]
        at = [i+1 for i,file in enumerate(files) if file in gold]
        official = dict(zip(report["metric_order"],model["metrics"][offsets[q]],strict=True))
        observed[q] = dict(gold_size=len(gold),original_ranks=at,official={m:official[m] for m in NATIVE})
    assert len(observed)==345
    return observed


def score(order, labels):
    truth=set(labels["original_ranks"])
    top=[i+1 for i,j in enumerate(order) if j+1 in truth]
    first=min(top,default=next((k for k in sorted(truth) if k>20),0))
    return {**{"Recall@"+str(k):sum(i<=k for i in top)/labels["gold_size"] for k in (1,5,10,20)},
            "Hit@5":int(bool(top and top[0]<=5)), "MRR":1/first if first else 0}


@lru_cache(maxsize=1)
def draws(n):
    rng=random.Random(64027)
    return [rng.choices(range(n),k=n) for _ in range(10000)]


def interval(xs):
    xs=sorted(xs)
    def quantile(p):
        t=p*(len(xs)-1)
        j=floor(t)
        return xs[j]+(xs[min(len(xs)-1,j+1)]-xs[j])*(t-j)
    return [quantile(.025),quantile(.975)]


def effects(rows, delta, with_interval):
    projects=defaultdict(list)
    for q,d in delta.items():
        projects[rows[q]["repo"]].append(d)
    names=sorted(projects)
    totals=[sum(projects[p]) for p in names]
    counts=[len(projects[p]) for p in names]
    means=[s/n for s,n in zip(totals,counts,strict=True)]
    out=dict(query=mean(delta.values()),repo=mean(means),wins=sum(d>0 for d in delta.values()),
             losses=sum(d<0 for d in delta.values()),ties=sum(d==0 for d in delta.values()),
             by_repo=dict(zip(names,means)))
    if with_interval:
        out["query_ci"]=interval([sum(totals[j] for j in sample)/sum(counts[j] for j in sample) for sample in draws(len(names))])
        out["repo_ci"]=interval([sum(means[j] for j in sample)/len(sample) for sample in draws(len(names))])
        out["leave_one_out"]={p:(sum(totals)-totals[i])/(sum(counts)-counts[i]) for i,p in enumerate(names)}
    return out


def evaluate(tag,truth):
    inputs=read(HERE/(tag+"-inputs.json.gz"))
    ranks=read(HERE/(tag+"-ranks.json.gz"))
    per={}
    max_error=0.
    for q, x in ranks.items():
        per[q]={m:score(x["orders"][m],truth[q]) for m in METHODS}
        err=max(abs(per[q]["native"][k]-truth[q]["official"][k]) for k in NATIVE)
        assert err<=1e-6
        max_error=max(max_error,err)
        assert all(g["Recall@20"]==per[q]["native"]["Recall@20"] for g in per[q].values())
    groups={"all":list(inputs)}
    for kind in sorted({i["kind"] for i in inputs.values()}):
        groups[kind]=[q for q,i in inputs.items() if i["kind"]==kind]
    groups["supported"]=[q for q,r in ranks.items() if r["supported"]]
    groups["unsupported"]=[q for q,r in ranks.items() if not r["supported"]]
    totals={}
    contrasts=list(dict.fromkeys([(m,"native") for m in METHODS if m!="native"]+
                                [("restricted",m) for m in ("history","unrestricted","gate","history_direction","path_direction","placebo")]))
    for group,ids in groups.items():
        metrics={m:{k:mean(per[q][m][k] for q in ids) for k in METRICS} for m in METHODS}
        pairs={}
        for a,b in contrasts:
            diff={q:per[q][a]["Recall@5"]-per[q][b]["Recall@5"] for q in ids}
            values=effects(inputs,diff,group=="all")
            values["changed_sets"]=sum(set(ranks[q]["orders"][a][:5])!=set(ranks[q]["orders"][b][:5]) for q in ids)
            pairs[a+"-"+b]=values
        totals[group]=dict(n=len(ids),metrics=metrics,comparisons=pairs)
    return per, dict(groups=totals,baseline_checked=len(per)*len(NATIVE),max_absolute_error=max_error)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--collect",action="store_true")
    p.add_argument("--verify",action="store_true")
    p.add_argument("--cache",type=Path,default=BASE)
    a=p.parse_args()
    seal=read(HERE/"seal.json")
    assert seal["actor"]==digest(HERE/"predict.py") and seal["protocol"]==digest(HERE/"PROTOCOL.md")
    results={}
    for tag in SOURCES:
        record=seal["pools"][tag]
        for field in ("inputs","ranks"):
            assert record[field]==digest(HERE/(tag+"-"+field+".json.gz"))
        file=HERE/(tag+"-truth.json.gz")
        if a.collect:
            new=collect(tag,a.cache)
            if a.verify:
                assert new==read(file)
            else:
                write(file,new)
        per,results[tag]=evaluate(tag,read(file))
        out=HERE/(tag+"-graded.json.gz")
        if a.verify:
            assert read(out)==per
        else:
            write(out,per)
        group=results[tag]["groups"]["all"]
        primary=group["comparisons"]["restricted-native"]
        print(tag,{m:round(v["Recall@5"],6) for m,v in group["metrics"].items()})
        print({k:primary[k] for k in ("query","repo","query_ci","repo_ci","wins","losses","ties")})
    out=HERE/"results.json.gz"
    if a.verify:
        assert results==read(out)
    else:
        write(out,results)
