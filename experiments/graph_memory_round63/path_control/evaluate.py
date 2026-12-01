"""Grade immutable predictions against official per-query labels and matched controls."""
import argparse
from collections import defaultdict
from math import ceil, comb, floor, isclose
import random
from statistics import fmean

from rank import DENSE, HERE, INPUT, INPUT_SHA, METHODS, PROTO, digest, read, write

CONTRASTS = (("path_history","path"),("path_history","path_reassigned"),
             ("history","native"),("path","native"),("path_history","history"))
LABEL_SHA = "d19be91d37d9c3ada14d3095a8252166daf31dae2f7c1d755a887c952614f73d"


def grade(order,truth):
    hits = {i+1 for i,c in enumerate(order) if c in truth["inside"]}
    first = min(hits,default=truth["tail"])
    return {**{f"Recall@{k}":sum(i<=k for i in hits)/truth["gold_size"] for k in (1,5,10,20)},
            "Hit@5":int(bool(hits) and min(hits)<=5),"MRR":1/first if first else 0}


def quant(vals,p):
    x=p*(len(vals)-1)
    return vals[floor(x)]+(x-floor(x))*(vals[ceil(x)]-vals[floor(x)])


def compare(ids,inputs,graded,ranks,a,b,interval):
    groups=defaultdict(list)
    changed=0
    for q in ids:
        groups[inputs[q]["repo"]].append(graded[q][a]["Recall@5"]-graded[q][b]["Recall@5"])
        changed+=set(ranks[q][a][:5])!=set(ranks[q][b][:5])
    ds=[v for vs in groups.values() for v in vs]
    wins=sum(v>0 for v in ds)
    losses=sum(v<0 for v in ds)
    n=wins+losses
    out=dict(delta=fmean(ds),tie=len(ds)-n,win=wins,loss=losses,
             sign_p_two_sided=min(1.,2*sum(comb(n,k) for k in range(min(wins,losses)+1))/2**n),
             changed_sets=changed,project_macro=fmean(map(fmean,groups.values())),
             project_wtl=[sum(1 for v in groups.values() if test(sum(v))) for test in (lambda x:x>1e-12,lambda x:x<-1e-12,lambda x:abs(x)<1e-12)])
    if interval:
        units=[(sum(groups[p]),len(groups[p])) for p in sorted(groups)]
        rng=random.Random(63068)
        samples=[]
        for _ in range(10000):
            sample=rng.choices(units,k=len(units))
            samples.append(sum(v for v,n in sample)/sum(n for v,n in sample))
        samples.sort()
        out["repo_bootstrap"]=[quant(samples,.025),quant(samples,.975)]
    return out


def evaluate():
    seal=read(HERE/"seal.json")
    assert seal["inputs"]==INPUT_SHA==digest(INPUT) and digest(HERE/"PROTOCOL_RU.md")==PROTO
    assert seal["files_read_during_prediction"]==["PROTOCOL_RU.md","inputs.json.gz"]
    for f in ("rank.py","ranks.json.gz","coverage.json.gz","PROTOCOL_RU.md"):
        assert seal[f]==digest(HERE/f)
    ranks=read(HERE/"ranks.json.gz")
    notes=read(HERE/"coverage.json.gz")
    inputs=read(INPUT)
    assert digest(DENSE/"labels.json.gz")==LABEL_SHA
    labels=read(DENSE/"labels.json.gz")
    former=read(DENSE/"ranks.json.gz")
    assert ranks.keys()==inputs.keys()==notes.keys()==labels["observations"].keys()
    scored={}
    for q,r in inputs.items():
        obs=labels["observations"][q]
        assert ranks[q]["native"]==former[q]["native"] and ranks[q]["history"]==former[q]["count"]
        scored[q]={a:grade(v,obs) for a,v in ranks[q].items()}
        assert all(isclose(v,scored[q]["native"][k],abs_tol=1e-12) for k,v in obs["official"].items())
        assert all(isclose(row["Recall@20"],obs["official"]["Recall@20"]) for row in scored[q].values())
    sets={"overall":sorted(inputs),"anchored":sorted(q for q,r in inputs.items() if r["anchors"])}
    for q,r in sorted(inputs.items()):
        for match in (r["kind"],"repo:"+r["repo"]):
            sets.setdefault(match,[]).append(q)
    result={}
    for name,ids in sets.items():
        means={a:{k:fmean(scored[q][a][k] for q in ids) for k in scored[ids[0]][a]} for a in METHODS}
        if name in labels["author"]:
            assert all(isclose(means["native"][k],v,abs_tol=1e-12) for k,v in labels["author"][name].items())
        effects={a+"-"+b:compare(ids,inputs,scored,ranks,a,b,name=="overall" and (a,b) in CONTRASTS[:2])
                 for a,b in CONTRASTS}
        coverage={k:sum(notes[q][k]>0 for q in ids) for k in ("path_positive","history_positive","assignments_changed","nontrivial_blocks")}
        result[name]=dict(n=len(ids),projects=len({inputs[q]["repo"] for q in ids}),query_coverage=coverage,
                          total_changed_history_slots=sum(notes[q]["assignments_changed"] for q in ids),means=means,effects=effects)
    return scored,result


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    graded,result=evaluate()
    for f,obj in (("per-query.json.gz",graded),("results.json.gz",result)):
        if args.verify:
            assert read(HERE/f)==obj
        else:
            write(HERE/f,obj)
    print("All 287 native per-query metrics, four native summary rows, and both reused arm permutations reproduced.")
