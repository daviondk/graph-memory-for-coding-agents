"""Evaluate one frozen cascade and a repository-held-out choice among its three constituents."""
import json
import sys
from forecast import HERE, READER, load, save

def paired(rows,a,b):
    from collections import Counter,defaultdict
    from math import comb
    import random
    groups=defaultdict(list)
    for r in rows.values():
        groups[r["repo"]].append((r["ranks"][a]==1)-(r["ranks"][b]==1))
    by=[(len(v),sum(v)) for _,v in sorted(groups.items())]
    rng=random.Random(72072)
    def interval(vals):
        vals.sort()
        def at(p):
            x=(len(vals)-1)*p
            fn=int(x)
            return vals[fn]+(x-fn)*(vals[fn+1]-vals[fn])
        return [at(.025),at(.975)]
    out=[]
    for _ in range(10000):
        cluster=rng.choices(by,k=len(by))
        out.append(sum(v for n,v in cluster)/sum(n for n,v in cluster))
    raw=Counter(i for values in groups.values() for i in values)
    n=raw[-1]+raw[1]
    return dict(n=len(rows),win=raw[1],loss=raw[-1],tie=raw[0],delta=(raw[1]-raw[-1])/len(rows),
                bootstrap_ci=interval(out),
                mcnemar=min(1.,2*sum(comb(n,j) for j in range(min(raw[-1],raw[1])+1))/2**n))


def main(verify):
    native=load(READER.parent/"retrieval/predictions.json.gz")
    truth=load(READER/"per-target.json.gz")
    frozen=load(HERE/"predictions.json.gz")
    single=("text","recent","selected")
    projects=sorted({v["repo"] for v in truth.values()})
    train={}
    lopo={}
    for project in projects:
        training=[v for v in truth.values() if v["repo"]!=project]
        score={m:sum(v["arms"][m]["rank"]==1 for v in training) for m in single}
        train[project]=dict(n=len(training),counts=score)
        lopo[project]=max(single,key=score.get)
    cols=("fusion","recent","text","selected","lopo","rrf")
    graded={}
    for q,r in truth.items():
        doc=r["repo"]
        order=[native["docids"][j] for j in native["queries"][q]["rrf"]]
        z=frozen["queries"][q]
        chosen=z["chosen"]
        new_order=[chosen,*[i for i in order if i!=chosen]]
        d=next(i for i,f in enumerate(new_order,1) if f in r["gold"])
        ranks={m:r["arms"][m]["rank"] for m in single+("rrf",)}
        ranks.update(fusion=d,lopo=ranks[lopo[doc]])
        picks={m:r["arms"][m]["chosen"] for m in single+("rrf",)}
        picks.update(fusion=chosen,lopo=picks[lopo[doc]])
        graded[q]=dict(repo=doc,allowed=r["allowed"],branch=z["branch"],ranks=ranks,chosen=picks,lopo_policy=lopo[doc])
    metrics={}
    for m in cols:
        arr=[v["ranks"][m] for v in graded.values()]
        metrics[m]=dict(n=len(arr),hit1=arr.count(1),hit3=sum(r<=3 for r in arr),hit5=sum(r<=5 for r in arr),
                        mrr300=sum(1/r for r in arr)/len(arr))
    costs=load(READER/"results.json")["resources"]
    controls={a:paired(graded,"fusion",a) for a in cols[1:]}
    changes={a:sum(v["chosen"][a]!=v["chosen"]["fusion"] for v in graded.values()) for a in cols[1:]}
    fusion_cost=dict(frozen["resources"],archived_elapsed_s=frozen["archived_elapsed_s"])
    plan=load(READER/"packs.json.gz")
    qwen={p["pack"]:p for p in map(json.loads,(READER/"answers.jsonl").read_bytes().splitlines())}
    lopo_hashes={r["packs"][lopo[truth[q]["repo"]]] for q,r in plan["queries"].items() if r["allowed"]}
    lopo_cost=dict(physical_calls=len(lopo_hashes),input_tokens=sum(qwen[j]["input_tokens"] for j in sorted(lopo_hashes)),
                   archived_elapsed_s=sum(qwen[j].get("elapsed_s",0) for j in sorted(lopo_hashes)))
    res=dict(metrics=metrics,paired=controls,changed_choice=changes,training=train,lopo=lopo,
             resources=dict(cascade=fusion_cost,lopo=lopo_cost,single={m:costs[m] for m in single}))
    save(HERE/"per-target.json.gz",graded,verify)
    save(HERE/"results.json",res,verify)
    print(metrics,controls["recent"],changes,lopo_cost)


if __name__=="__main__":
    main("--verify" in sys.argv)
