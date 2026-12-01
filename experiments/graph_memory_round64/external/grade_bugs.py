"""Evaluate the frozen file-localization rankings against cleaned BugsJS fix paths."""
import argparse
from collections import Counter, defaultdict
from math import floor,ceil
import random
from statistics import mean
from collect import HERE,digest,read,write

METHODS=("native","path","history","path_history","path_reassigned")
MEASURES=("Recall@1","Recall@5","Recall@10","Recall@20","Hit@5","MRR@20")
PAIRS=(("path_history","path"),("path_history","native"),("history","native"),
       ("path","native"),("path_history","path_reassigned"))
SCOPES=("explicit","with_inferred")


def metrics(order,paths,gold):
    places=[r for r,i in enumerate(order,1) if paths[i] in gold]
    return {**{f"Recall@{k}":sum(r<=k for r in places)/len(gold) for k in (1,5,10,20)},
            "Hit@5":float(bool(places and places[0]<=5)), "MRR@20":1/places[0] if places else 0}


def quant(vals,p):
    x=p*(len(vals)-1)
    return vals[floor(x)]+(x-floor(x))*(vals[ceil(x)]-vals[floor(x)])


def compare(ids,qrows,ranks,grades,scope,condition,a,b,with_intervals):
    projects=defaultdict(list);counts=Counter()
    for q in ids:
        da=grades[q][condition][scope][a]["Recall@5"]-grades[q][condition][scope][b]["Recall@5"]
        projects[qrows[q]["project"]].append(da)
        counts["wins" if da>0 else "losses" if da<0 else "ties"]+=1
        counts["changed_set"]+=set(ranks[q][scope][a][:5])!=set(ranks[q][scope][b][:5])
        counts["changed_order"]+=ranks[q][scope][a][:5]!=ranks[q][scope][b][:5]
    values=[(sum(v),len(v)) for _,v in sorted(projects.items())]
    stats=dict(query=sum(x for x,n in values)/sum(n for x,n in values),
               macro=mean(x/n for x,n in values), counts={k:counts[k] for k in
                          ("wins","losses","ties","changed_set","changed_order")})
    if with_intervals:
        rng=random.Random(64001);query=[];macro=[]
        for _ in range(10000):
            sample=rng.choices(values,k=len(values))
            query.append(sum(x for x,n in sample)/sum(n for x,n in sample))
            macro.append(mean(x/n for x,n in sample))
        for key,seq in (("ci_query",query),("ci_macro",macro)):
            seq.sort()
            stats[key]=[quant(seq,.025),quant(seq,.975)]
    return stats


def evaluate(prefix=""):
    registry=read("inventory.json.gz")["selected"]
    source=read(prefix+"source.json.gz")["rows"]
    fixed=read(prefix+"labels.json.gz")
    ranks=read(prefix+"ranks.json.gz"); actors=read(prefix+"actor-inputs.json.gz")
    seal=read(prefix+"seal.json")
    for field,name in (("source","source.json.gz"),("ranks","ranks.json.gz"),("projection","actor-inputs.json.gz")):
        assert digest((HERE/(prefix+name)).read_bytes())==seal[field]
    ids=sorted(fixed["rows"])
    per={};qrows={}
    for q in ids:
        gold=set(fixed["rows"][q])
        pool=[p for p,score in actors[q]["pool"]]
        literal={p for p,match in actors[q]["anchor_matches"].values()}
        assert len(pool)==len(set(pool))
        qrows[q]=dict(project=registry[q]["project"], explicit=bool(literal),
                      inferred=bool(actors[q]["stored"]["with_inferred"]["anchors"]) and not literal,
                      size_base=len(source[q]["tree"]),gold_n=len(gold), gold_base=len(gold&set(source[q]["tree"])),
                      gold_pool=len(gold&set(pool)),gold_explicit=len(gold&literal),
                      signal_explicit=actors[q]["stored"]["explicit"]["coverage"]["history_positive"]>0,
                      signal_inferred=actors[q]["stored"]["with_inferred"]["coverage"]["history_positive"]>0)
        per[q]={}
        for condition,targets in (("all_gold",gold),("unmentioned_gold",gold-literal)):
            if not targets: continue
            per[q][condition]={}
            for scope in SCOPES:
                orders=ranks[q][scope]
                assert all(sorted(v)==list(range(len(pool))) for v in orders.values())
                out={k:metrics(orders[k],pool,targets) for k in METHODS}
                assert len({v["Recall@20"] for v in out.values()})==1
                per[q][condition][scope]=out
    groups={"all":ids,"with_literal":[q for q in ids if qrows[q]["explicit"]],
            "without_literal":[q for q in ids if not qrows[q]["explicit"]]}
    groups.update({"repo:"+p:[q for q in ids if qrows[q]["project"]==p] for p in sorted({v["project"] for v in qrows.values()})})
    summaries={}
    for condition in ("all_gold","unmentioned_gold"):
        for scope in SCOPES:
            for label,subset in groups.items():
                qs=[q for q in subset if condition in per[q]]
                if not qs: continue
                stats={m:{v:mean(per[q][condition][scope][m][v] for q in qs) for v in MEASURES} for m in METHODS}
                delta={a+"-"+b:compare(qs,qrows,ranks,per,scope,condition,a,b,
                                      label=="all" and condition=="all_gold") for a,b in PAIRS}
                summaries["/".join((condition,scope,label))]=dict(n=len(qs),metrics=stats,contrasts=delta)
    return dict(by_id=qrows,gradeable=len(ids),failures=fixed["failures"],groups=summaries),per


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--article",action="store_true")
    args=cli.parse_args()
    prefix="article-" if args.article else ""
    summary,per=evaluate(prefix)
    write(prefix+"results.json.gz",summary,args.verify); write(prefix+"graded.json.gz",per,args.verify)
    for k in ("all_gold/explicit/all","all_gold/with_inferred/all"):
        row=summary["groups"][k]
        print(k,row["n"],{m:round(v["Recall@5"]*100,2) for m,v in row["metrics"].items()},row["contrasts"]["path_history-path"])
