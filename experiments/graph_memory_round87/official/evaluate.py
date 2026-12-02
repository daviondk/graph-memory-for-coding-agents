"""Build the frozen ARB Code2Test orders first, then join the author's relevance labels."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from archive import Archive, exhaustive, server_query, replay, METHODS
from audit import audit


HERE = Path(__file__).resolve().parent
R56 = HERE.parents[1] / "graph_memory_round56/code2test"
SOURCES = ("embed4", "embed8", "lexical", "repomap")
PRED = HERE/"predictions.json.gz"
ITEMS = HERE/"per_query.json.gz"
RESULT = HERE/"results.json"
INPUTS = ("roster.json", "publisher.json.gz", "catalog.json.gz", "ground-truth.json.gz", "community.json.gz")


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def store(path, value, verify):
    if verify or path.exists():
        assert read(path)==value, path
    else:
        body=(json.dumps(value,separators=(",",":"),sort_keys=True)+"\n").encode()
        with path.open("xb") as f:
            f.write(gzip.compress(body,mtime=0) if path.suffix==".gz" else body)


def predict():
    roster=read(R56/"roster.json")
    sources=read(R56/"publisher.json.gz")
    catalog=read(R56/"catalog.json.gz")
    output={}
    for q,r in sorted(roster.items()):
        if not r["eligible"]:
            continue
        paths=catalog[r["base"]]
        assert paths==sorted(set(paths))
        positions={p:i for i,p in enumerate(paths)}
        lists=[[positions[p] for p in sources[q][s]] for s in SOURCES]
        assert all(len(row)==20 for row in lists)
        storage=Archive(lists)
        gold_free=exhaustive(lists)[:20]
        assert server_query(lists,5)==gold_free[:5]
        width=max(2,((len(paths)-1).bit_length()+7)//8)
        cost={}
        for w in (width,8):
            cost[str(w)]={}
            for m in METHODS:
                ans=replay(storage,m,w,5)
                assert ans.pop("answer")==gold_free[:5],(m,q)
                cost[str(w)][m]=ans
            cost[str(w)]["full"]=dict(rounds=20,entries=sum(map(len,lists)),bytes=w*sum(map(len,lists)))
            cost[str(w)]["server"]=dict(rounds=1,entries=5,bytes=5*w)
        output[q]=dict(repo=r["repo"],width=width,catalog_size=len(paths),ranking=[paths[f] for f in gold_free],
                       archive_entries=sum(map(len,lists)),files=len(storage.mask),cost=cost)
    return output


def metrics(files,gold):
    assert len(set(files))==len(files)
    ranks=[i+1 for i,f in enumerate(files) if f in gold]
    top=[i for i in ranks if i<=5]
    scores=dict(recall5=len(top)/len(gold),hit5=int(bool(top)),mrr5=1/min(top) if top else 0)
    if len(files)>=20:
        scores["recall20"]=sum(i<=20 for i in ranks)/len(gold)
    return scores


def analyze(predictions,verify):
    gold=read(R56/"ground-truth.json.gz")
    community=read(R56/"community.json.gz")
    sources=read(R56/"publisher.json.gz")
    graded={}
    for q,data in predictions.items():
        rankings={s:sources[q][s] for s in SOURCES}
        rankings.update(community[q])
        rankings["rrf"]=data["ranking"]
        graded[q]={key:metrics(value,set(gold[q])) for key,value in rankings.items()}
    store(ITEMS,graded,verify)
    quality={method:{metric:float(np.mean([d[method][metric] for d in graded.values()]))
                     for metric in graded[next(iter(graded))][method]}
             for method in graded[next(iter(graded))]}
    population=list(predictions.values())
    projects=sorted({d["repo"] for d in population})
    idx=[projects.index(d["repo"]) for d in population]
    rng=np.random.default_rng(870114)
    draws=rng.integers(len(projects),size=(10000,len(projects)))
    counts=np.bincount(idx)[draws].sum(1)
    def paired(values):
        stats=np.bincount(idx,weights=values)[draws].sum(1)/counts
        return dict(mean=float(np.mean(values)),ci95=np.quantile(stats,[.025,.975]).tolist(),
                    wins=int(sum(v>0 for v in values)),ties=int(sum(v==0 for v in values)),losses=int(sum(v<0 for v in values)))
    costs={}
    for mode in ("catalog","8"):
        width=lambda row:str(row["width"]) if mode=="catalog" else mode
        means={}
        for method in [*METHODS,"full","server"]:
            logs=[row["cost"][width(row)][method] for row in population]
            means[method]={k:sum(l[k] for l in logs) for k in ("bytes","rounds","entries")}
        comparisons={}
        for base,new in [("nra",m) for m in METHODS[1:]]+[("both","floor"),("tail","both"),("mask","both")]:
            for overhead in (0,8):
                def charge(row,m):
                    record=row["cost"][width(row)][m]
                    return record["bytes"]+overhead*record["rounds"]
                comparisons[f"{base}-{new}/{overhead}"]=paired([charge(r,base)-charge(r,new) for r in population])
        costs[mode]=dict(sums=means,contrasts=comparisons)
    reference=read(R56/"prediction-seal.json")
    # Sealed samples and native source rankings are anchored in the earlier release.
    for name in ("roster.json","publisher.json.gz","catalog.json.gz","community.json.gz"):
        digest=sha256((R56/name).read_bytes()).hexdigest()
        assert reference[name]==digest
    return dict(n=len(population),repos=len(projects),input_sha256={f:sha256((R56/f).read_bytes()).hexdigest() for f in INPUTS},
                prediction_sha256=sha256(PRED.read_bytes()).hexdigest(),quality=quality,
                widths=dict(Counter(str(row["width"]) for row in population)),costs=costs,
                bounds_audit=audit(),heldout=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    predicted=predict()
    store(PRED,predicted,args.verify)
    results=analyze(read(PRED),args.verify)
    store(RESULT,results,args.verify)
    print(results["n"],"cases;",results["repos"],"repositories")
    for mode,cost in results["costs"].items():
        print(mode,cost["sums"],cost["contrasts"]["nra-both/0"],cost["contrasts"]["nra-floor/0"])
    print("Quality",results["quality"])
    print("Audit",results["bounds_audit"])


if __name__=="__main__":
    main()
