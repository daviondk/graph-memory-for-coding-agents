"""Grade the frozen integer slates against the official declared evidence IDs, after forecast publication."""
import argparse
from collections import Counter,defaultdict
from statistics import mean,median

import numpy as np

from generate import verify
from projection import HERE,PARENT,h,read,store


def pair(data,left,right):
    by=defaultdict(list)
    differences=[]
    for r in data:
        delta=int(r["hits"][left]==r["needed"])-int(r["hits"][right]==r["needed"])
        by[r["component"]].append(delta)
        differences.append(delta)
    groups=sorted(by)
    draw=np.random.default_rng(840707).integers(len(groups),size=(10000,len(groups)))
    counts=np.array([len(by[g]) for g in groups])
    sums=np.array([sum(by[g]) for g in groups])
    estimates=sums[draw].sum(axis=1)/counts[draw].sum(axis=1)
    return {"delta":mean(differences),"ci95":np.quantile(estimates,[.025,.975]).tolist(),
            "wins":differences.count(1),"losses":differences.count(-1),"ties":differences.count(0)}


def aggregate(rows):
    names=sorted(set.intersection(*(set(r["hits"]) for r in rows)))
    return {"n":len(rows),"components":len({r["component"] for r in rows}),
            "needs_over_two":sum(r["needed"]>2 for r in rows),
            "methods":{name:{"all":sum(r["hits"][name]==r["needed"] for r in rows),
                             "any":sum(r["hits"][name]>0 for r in rows),
                             "mean_fraction":mean(r["hits"][name]/r["needed"] for r in rows),
                             "replacements":sum(r["chosen"][name]!=r["chosen"]["Papr"] for r in rows)}
                       for name in names},
            "Qwen_minus":{name:pair(rows,"Qwen",name) for name in names if name!="Qwen"},
            "agreement":{arm:sum(r["agrees"][arm] for r in rows)
                         for arm in set.intersection(*(set(r["agrees"]) for r in rows))},
            "types":dict(Counter(r["type"] for r in rows))}


def grade():
    verify()
    path=PARENT/"labels.json.gz"
    assert h(path.read_bytes())==read(PARENT/"budget/sources.json")["files"]["labels.json.gz"]
    labels=read(path)
    preds=read("predictions.json.gz")
    rows=[]
    for p in preds:
        lab=labels[p["row"]]
        assert lab["row"]==p["row"] and not lab["abs"] and lab["split"]=="test"
        gold=set(lab["declared"])
        assert gold and p["anchor"] not in p["reserve"] and len(set(p["reserve"]))==3
        chosen=dict(p["second"])
        best=max(p["reserve"],key=lambda x:len(gold&{p["anchor"],x}))
        chosen["PoolOracle"]=best
        hits={arm:len(gold&{p["anchor"],x}) for arm,x in chosen.items()}
        rows.append({"row":p["row"],"type":lab["type"],"needed":len(gold),"component":lab["component"],
                     "chosen":chosen,"hits":hits,"agrees":{arm:a is not None and a==b for arm,(a,b) in p["choices"].items()}})
    journal=read("calls.json.gz")
    calls=list(journal.values())
    positions={}
    for arm in ("Qwen","Swapped"):
        counts=Counter()
        for p in preds:
            if arm not in p["choices"]:
                continue
            a,b=(journal[f"{p['row']}/{arm}/{j}"]["choice"] for j in (0,1))
            counts[(a or "-")+"/"+(b or "-")]+=1
        positions[arm]=dict(counts)
    computed={"all96":aggregate(rows),"ablation48":aggregate(rows[:48]),
              "output_letter_pairs":positions,
              "runtime":{"calls":len(calls),"valid":sum(v["choice"] is not None for v in calls),
                         "tokens_evaluated":sum(v.get("evaluated",0) for v in calls),
                         "tokens_generated":sum(v.get("generated",0) for v in calls),
                         "call_seconds":sum(v["elapsed_s"] for v in calls),
                         "median_seconds":median(v["elapsed_s"] for v in calls),
                         "prefill_seconds":sum((v.get("prompt_ms") or 0) for v in calls)/1000,
                         "decoding_seconds":sum((v.get("decode_ms") or 0) for v in calls)/1000,
                         "errors":dict(Counter(v["error"] for v in calls if "error" in v))}}
    return rows,computed


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    outcomes,result=grade()
    store("scores.json.gz",outcomes,args.verify)
    store("results.json",result,args.verify)
    print("All@2, Qwen minus Papr:",result["all96"]["Qwen_minus"]["Papr"],"at n=96")

