"""Evaluate the frozen first-read candidates against the R64 clean-fix file targets."""
import argparse
from collections import Counter, defaultdict
from math import floor
from pathlib import Path
import random
from statistics import mean, median
from predict import ARMS, HERE, OLD, read, digest, store, expand

MEASURES=("Recall@1","Recall@5","Recall@10","Recall@20","Hit@5","MRR")
PAIRS=(("direct_history","direct"),("direct_history","native"),("direct","native"),
       ("direct_history","placebo"),("direct_history","history"),("history","first_history"),
       ("direct_history","fixed_direct_history"),("fixed_direct_history","fixed_direct"),
       ("first_history","native"),("issue_history","native"))

def metrics(order,targets):
    at=[i for i,p in enumerate(order,1) if p in targets]
    assert len(at)==len(targets) and targets
    return {**{f"Recall@{k}":sum(i<=k for i in at)/len(targets) for k in (1,5,10,20)},
            "Hit@5":int(at[0]<=5),"MRR":1/at[0]}

def interval(seq):
    seq=sorted(seq)
    def quant(p):
        loc=(len(seq)-1)*p
        i=floor(loc)
        return seq[i]+(loc-i)*(seq[min(i+1,len(seq)-1)]-seq[i])
    return [quant(.025),quant(.975)]

def contrast(per,records,a,b,ids):
    deltas={q:per[q]["grade"][a]["Recall@5"]-per[q]["grade"][b]["Recall@5"] for q in ids}
    by=defaultdict(list)
    for q,x in deltas.items():by[records[q]["repo"]].append(x)
    rng=random.Random(65031);names=sorted(by);groups=[(sum(by[n]),len(by[n])) for n in names]
    query_draw=[];macro_draw=[]
    for _ in range(10000):
        sample=rng.choices(groups,k=len(groups))
        query_draw.append(sum(x for x,n in sample)/sum(n for x,n in sample))
        macro_draw.append(sum(x/n for x,n in sample)/len(sample))
    return dict(query=mean(deltas.values()),projects=mean(mean(v) for v in by.values()),ci=interval(query_draw),
                project_ci=interval(macro_draw),wins=sum(x>0 for x in deltas.values()),losses=sum(x<0 for x in deltas.values()),
                ties=sum(x==0 for x in deltas.values()),changes={q:v for q,v in deltas.items() if v},
                projects_by_name={n:mean(by[n]) for n in names})

def summarize():
    seal=read(HERE/"seal.json")
    for path,sig in seal["digest"].items():
        assert digest((HERE.parents[1]/path).read_bytes())==sig
    rows=read(HERE/"ranks.json.gz");obs=read(HERE/"observations.json.gz")
    labels=read(OLD/"article-labels.json.gz")["rows"]
    old=read(OLD/"article-results.json.gz")["groups"]
    assert rows.keys()==obs.keys()==labels.keys() and len(rows)==87
    per={};mechanism=Counter();new_totals={a:Counter() for a in ARMS}
    for q,r in rows.items():
        gold=set(labels[q]);native=r["native_paths"];native20=set(native[:20]);first=native[0];o=obs[q]
        remaining=gold-{first} if o["status"]=="ok" else gold
        direct=set(r["imports"]);graph=set(r["support"]);placebo=set(r["placebo"])
        episode_count=sum(map(len,r["slots"].values()))
        mechanism.update(queries=1,full_tree_paths=len(native),read_ok=o["status"]=="ok",bytes=o["bytes"],
                         attempts=o["attempts"],gold=len(gold),sources_gold=int(o["status"]=="ok" and first in gold),
                         direct_anchors=len(direct),direct_queries=bool(direct),direct_covered=len(direct&gold),
                         direct_covered_outside20=len(direct&gold-native20),history_lookups=len(r["slots"]),retained_slots=episode_count,
                         unique_commits_per_query=len({sh for evs in r["slots"].values() for sh in evs}),
                         graph_paths=len(graph),graph_queries=bool(graph),graph_covered=len(graph&gold),
                         graph_covered_queries=bool(graph&gold),graph_covered_outside20=len((graph&gold)-native20),
                         placebo_paths=len(placebo),reassigned_scores=sum(r["support"].get(f,0)!=r["placebo"].get(f,0) for f in graph|placebo))
        grade={};nextgrade={};novel={};tops={}
        for arm in ARMS:
            order=expand(r,arm); grade[arm]=metrics(order,gold);tops[arm]=order[:5]
            if remaining: nextgrade[arm]=metrics(order,remaining)
            added=set(order[:5])-native20
            novel[arm]=[len(added),len(added&gold)]
            new_totals[arm].update(novel_positions=len(added),novel_targets=len(added&gold),novel_queries=bool(added),
                                   novel_target_queries=bool(added&gold),changed_top5=set(order[:5])!=set(native[:5]))
        per[q]=dict(gold=sorted(gold),grade=grade,remaining=nextgrade,novel=novel,top5=tops,
                    anchors=sorted(direct),historical_gold=sorted(graph&gold),direct_gold=sorted(direct&gold))
    def agg(ids,field):
        return {a:{k:mean(per[q][field][a][k] for q in ids) for k in MEASURES} for a in ARMS}
    ids=sorted(rows)
    new=agg(ids,"grade")
    oldnative=old["all_gold/explicit/all"]["metrics"]["native"]
    assert all(abs(new["native"][k]-oldnative[k])<1e-14 for k in ("Recall@1","Recall@5","Recall@10","Recall@20","Hit@5"))
    projects={p:[q for q in ids if rows[q]["repo"]==p] for p in sorted({r["repo"] for r in rows.values()})}
    groups={"all":ids,"direct_present":[q for q in ids if rows[q]["imports"]],
            "positive_graph":[q for q in ids if rows[q]["support"]]}
    return dict(metrics=new,n=len(ids),projects=len(projects),mechanism=dict(mechanism),novel=new_totals,
                primary_and_controls={a+"-"+b:contrast(per,rows,a,b,ids) for a,b in PAIRS},
                remaining=dict(n=sum(bool(p["remaining"]) for p in per.values()),metrics=agg([q for q in ids if per[q]["remaining"]],"remaining")),
                by_repo={p:dict(n=len(qs),direct=agg(qs,"grade")["direct"]["Recall@5"],main=agg(qs,"grade")["direct_history"]["Recall@5"],
                                native=agg(qs,"grade")["native"]["Recall@5"]) for p,qs in projects.items()},
                strata={n:dict(n=len(qs),metrics=agg(qs,"grade")) for n,qs in groups.items() if qs},
                old_comparators={s:old[f"all_gold/{s}/all"]["metrics"]["path_history"]["Recall@5"] for s in ("explicit","with_inferred")},
                bytes_median_per_read=median(o["bytes"] for o in obs.values() if o["status"]=="ok"),
                statuses=dict(Counter(o["status"] for o in obs.values())),input_label_sha=digest((OLD/"article-labels.json.gz").read_bytes())),per

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    result,per=summarize()
    store(HERE/"results.json.gz",result,args.verify)
    store(HERE/"per_query.json.gz",per,args.verify)
    print("Recall@5", {a:round(100*z["Recall@5"],3) for a,z in result["metrics"].items()})
    print("Primary",result["primary_and_controls"]["direct_history-direct"])
