"""Join the frozen shortlists with the official solution-file projection after forecast publication."""
import argparse
from collections import Counter,defaultdict
from functools import lru_cache
from hashlib import sha256
import random
from statistics import mean
import numpy as np
from expand import HERE,read,write
from grade import read_labels

def scores(files,gold):
    places=[i for i,p in enumerate(files,1) if p in gold]
    return {"Recall@15":sum(j<=15 for j in places)/len(gold),"Recall@20":len(places)/len(gold),
            "Hit@20":int(bool(places)),"MRR@20":1/min(places) if places else 0}

@lru_cache(maxsize=32)
def resamples(n):
    rng=random.Random(69071)
    return np.array([rng.choices(range(n),k=n) for _ in range(10000)])

def paired(rows,left,right):
    groups=defaultdict(list)
    for r in rows.values():
        groups[r["repo"]].append(r["scores"][left]["Recall@20"]-r["scores"][right]["Recall@20"])
    gs=[groups[r] for r in sorted(groups)];n=len(gs);sums=np.array(list(map(sum,gs)));sizes=np.array(list(map(len,gs)))
    draw=resamples(n);d=[v for g in gs for v in g]
    return dict(delta=mean(d),ci95=np.sort(sums[draw].sum(axis=1)/sizes[draw].sum(axis=1))[[249,9749]].tolist(),
                equal_repo=mean(map(mean,gs)),equal_repo_ci95=np.sort((sums/sizes)[draw].mean(axis=1))[[249,9749]].tolist(),
                wins=sum(v>1e-12 for v in d),losses=sum(v< -1e-12 for v in d),ties=sum(abs(v)<=1e-12 for v in d))

PAIRS=(("graph","direct"),("graph","native"),("graph","recent"),("direct","native"),("recent","direct"))
def summarize(rows):
    if not rows:
        return dict(n=0)
    example=next(iter(rows.values()))["scores"]
    return dict(n=len(rows),repos=len({x["repo"] for x in rows.values()}),
                mean={m:{k:mean(r["scores"][m][k] for r in rows.values()) for k in ks} for m,ks in example.items()},
                contrast={a+"-"+b:paired(rows,a,b) for a,b in PAIRS})

def evaluate(ranks,labels,snap):
    rows={};notes=Counter();changes={a+"-"+b:Counter() for a,b in PAIRS};modes=Counter();langs=Counter()
    for q,r in ranks.items():
        modes[r["mode"]]+=1;langs[r["language"]]+=1
        gold=set(labels["rows"][q]["gold"]);anchors=set(r["anchors"]);tree=set(snap[q]["catalog"])
        if not gold:
            notes["empty_gold"]+=1
            continue
        orders=r["orders"];remaining=gold-anchors;adjusted=None
        if remaining:
            adjusted={m:scores(ps,remaining) for m,ps in orders.items()}
        value={m:scores(ps,gold) for m,ps in orders.items()}
        counts={}
        for a,b in PAIRS:
            case=Counter()
            new=set(orders[a])-set(orders[b]);drop=set(orders[b])-set(orders[a])
            case["changed_order"]+=orders[a]!=orders[b];case["changed_set"]+=bool(new)
            case["new_candidates"]+=len(new);case["dropped_candidates"]+=len(drop)
            case["new_gold"]+=len(new&gold);case["lost_gold"]+=len(drop&gold)
            case["new_non_anchor_gold"]+=len(new&remaining);case["lost_non_anchor_gold"]+=len(drop&remaining)
            case["gained_first_hit"]+=value[a]["Hit@20"]>value[b]["Hit@20"];case["lost_last_hit"]+=value[a]["Hit@20"]<value[b]["Hit@20"]
            assert abs((value[a]["Recall@20"]-value[b]["Recall@20"])-(len(new&gold)-len(drop&gold))/len(gold))<1e-12
            key=a+"-"+b;changes[key].update(case);counts[key]=dict(case)
        row=dict(repo=r["repo"],language=r["language"],scores=value,non_anchor_scores=adjusted,differences=counts,
                 has_anchor=bool(anchors),graph_active=bool(r["graph_insertions"]),n_gold=len(gold),n_gold_named=len(gold&anchors),
                 n_gold_in_base=len(gold&tree))
        rows[q]=row
        notes.update(dict(tasks=1,with_anchor=bool(anchors),with_direct_insertions=bool(r["direct_insertions"]),
                     with_history=bool(r["evidence"]),with_graph_insertions=bool(r["graph_insertions"]),all_gold=len(gold),
                     gold_named=len(gold&anchors),gold_not_in_known_base=len(gold-tree) if r["mode"]!="no_catalog" else 0,
                     direct_insertion_slots=len(r["direct_insertions"]),graph_insertion_slots=len(r["graph_insertions"]),
                     recent_insertion_slots=len(r["recent_insertions"]),unique_source_events=len(r["evidence"])))
        for m,paths in orders.items():
            notes[m+"_gold_files"]+=len(set(paths)&gold)
            notes[m+"_non_anchor_gold_files"]+=len(set(paths)&remaining)
            notes[m+"_covered_issues"]+=bool(set(paths)&gold)
    rest={q:dict(repo=v["repo"],scores=v["non_anchor_scores"]) for q,v in rows.items() if v["non_anchor_scores"] is not None}
    return rows,dict(all=summarize(rows),gold_excluding_mentions=summarize(rest),active_graph=summarize({q:r for q,r in rows.items() if r["graph_active"]}),
                       anchor_not_in_gold=summarize({q:r for q,r in rows.items() if r["has_anchor"] and not r["n_gold_named"]}),
                       unresolved=summarize({q:r for q,r in rows.items() if not r["has_anchor"]}),
                       counts=dict(notes),differences={k:dict(v) for k,v in changes.items()},modes=dict(modes),languages=dict(langs))

def main(verify):
    seal=read(HERE/"seal.json")
    assert sha256((HERE/"ranks.json.gz").read_bytes()).hexdigest()==seal["ranks.json.gz"]
    labels_path=HERE/"labels.json.gz"
    if verify or labels_path.exists():
        truth=read(labels_path)
    else:
        truth=read_labels(HERE,read(HERE/"roster.json")["pins"],True);write(labels_path,truth)
    rows,results=evaluate(read(HERE/"ranks.json.gz"),truth,read(HERE/"snapshots.json.gz"))
    for n,obj in (("results.json",results),("per-issue.json.gz",rows)):
        if verify:
            assert read(HERE/n)==obj
        else:
            write(HERE/n,obj)
    print(results["counts"],results["all"]["contrast"]["graph-direct"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
