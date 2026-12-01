"""Paired ITT evaluation of the depth-preserving reorder with matched target and token budgets."""
import argparse
from collections import defaultdict
from statistics import mean
import random
import sys
from rank_depth import CONTROLS, HERE, PROTOCOL, R63, SOURCES, VARIANTS, digest, frozen_indices, read, source, write

sys.path.append(str(R63/"codenib"))
from evaluate_codenib import BUDGETS, METRICS, quantile, score

OTHERS=("history","path_history","native","guard_native","history_native_order","native_history_order")
CHECKS=("Recall@5","Recall@10","MRR","BCY@4000","BCY@8000","BCY@16000","BCY@32000")


def targets(panel):
    if panel=="codenib":
        path=R63/"codenib"/"labels.json.gz"
        assert digest(path)=="b28b72a9e7e2998c3d2e6612e44e200e2099e52a6aa77e922f2f260ce5bfef64"
        return read(path)["observations"]
    original=R63/"dense_transfer"/"labels.json.gz"
    assert digest(original)=="d19be91d37d9c3ada14d3095a8252166daf31dae2f7c1d755a887c952614f73d"
    truths=read(original)["observations"]
    costs=read(HERE/"qwen8-costs.json.gz")["costs"]
    assert costs.keys()==truths.keys()
    return {q:dict(gold_size=v["gold_size"],gold_ranks=[1+i for i in v["inside"]]+([v["tail"]] if v["tail"] else []),
                   costs=costs[q],expected=v["official"]) for q,v in truths.items()}


def bounds(task,selector,truth):
    frozen=frozen_indices(task)
    inside=set(selector[:10])
    positive={x-1 for x in truth["gold_ranks"] if x<=20}
    mobile=inside-frozen
    u=sum(i not in frozen for i in range(5))
    z=len(set(range(5)) & frozen & positive)
    s=len(mobile & positive)
    return [(z+max(0,u-len(mobile)+s))/truth["gold_size"],(z+min(u,s))/truth["gold_size"]]


def contrast(ids,other,tasks,orders,grades,intervals):
    deltas={}
    for q in ids:
        deltas[q]=[grades[q]["guard"][k]-grades[q][other][k] for k in CHECKS]
    by_project=defaultdict(list)
    for q in ids:
        by_project[tasks[q]["repo"]].append(deltas[q])
    cohorts=[by_project[p] for p in sorted(by_project)]
    metrics={}
    for j,k in enumerate(CHECKS):
        vals=[r[j] for r in deltas.values()]
        projects=[mean(row[j] for row in group) for group in cohorts]
        metrics[k]=dict(delta=mean(vals),project_macro=mean(projects),win=sum(x>0 for x in vals),loss=sum(x<0 for x in vals),tie=vals.count(0),
                        project_wtl=[sum(x>1e-12 for x in projects),sum(x< -1e-12 for x in projects),sum(abs(x)<=1e-12 for x in projects)])
    if intervals:
        rows=[(len(v),*[sum(r[j] for r in v) for j in range(len(CHECKS))]) for v in cohorts]
        draws=[[] for _ in CHECKS]
        rng=random.Random(64010)
        for _ in range(10000):
            sample=rng.choices(rows,k=len(rows));den=sum(x[0] for x in sample)
            for j in range(len(CHECKS)):
                draws[j].append(sum(x[j+1] for x in sample)/den)
        for k,bootstrap in zip(CHECKS,draws,strict=True):
            ordered=sorted(bootstrap)
            metrics[k]["cluster_interval"]=[quantile(ordered,.025),quantile(ordered,.975)]
    return dict(metrics=metrics,changed_order=sum(orders[q]["guard"]!=orders[q][other] for q in ids),
                changed_top5=sum(set(orders[q]["guard"][:5])!=set(orders[q][other][:5]) for q in ids),
                changed_top10=sum(set(orders[q]["guard"][:10])!=set(orders[q][other][:10]) for q in ids))


def panel_summary(panel,orders):
    tasks,_=source(panel)
    truth=targets(panel)
    archived=read(R63/("codenib/per-query.json.gz" if panel=="codenib" else "path_control/per-query.json.gz"))
    assert tasks.keys()==orders.keys()==truth.keys()==archived.keys()
    per_id={};ceilings={}
    for q,t in tasks.items():
        scores={method:score(order,truth[q]) for method,order in orders[q].items()}
        old=archived[q]
        for m in CONTROLS:
            for k,v in old[m].items():
                assert abs(v-scores[m][k])<1e-12,(panel,q,m,k)
        for m,(selector,preference) in VARIANTS.items():
            assert set(orders[q][m][:10])==set(orders[q][selector][:10])
            assert scores[m]["Recall@10"]==scores[selector]["Recall@10"]
        assert len({d["Recall@20"] for d in scores.values()})==1
        lo,hi=bounds(t,orders[q]["history"],truth[q])
        for method in ("history","guard","history_native_order"):
            assert lo<=scores[method]["Recall@5"]<=hi
        per_id[q]=scores;ceilings[q]=[lo,hi]
    ids=sorted(tasks)
    groups={"overall":ids}
    groups.update({kind:[q for q in ids if tasks[q]["kind"]==kind] for kind in sorted({v["kind"] for v in tasks.values()})})
    groups.update({"repo:"+repo:[q for q in ids if tasks[q]["repo"]==repo] for repo in sorted({v["repo"] for v in tasks.values()})})
    summaries={}
    for name,qs in groups.items():
        stats={m:{k:mean(per_id[q][m][k] for q in qs) for k in METRICS} for m in (*CONTROLS,*VARIANTS)}
        comps={b:contrast(qs,b,tasks,orders,per_id,name=="overall") for b in OTHERS}
        low=mean(ceilings[q][0] for q in qs);high=mean(ceilings[q][1] for q in qs)
        summaries[name]=dict(n=len(qs),metrics=stats,guard_minus=comps,oracle_range=[low,high],
                             requests_with_oracle_headroom=sum(ceilings[q][1]>per_id[q]["guard"]["Recall@5"] for q in qs))
    return dict(metrics=per_id,bounds=ceilings),summaries


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    seal=read(HERE/"seal.json")
    assert seal["protocol"]==digest(HERE/"PROTOCOL_RU.md")==PROTOCOL and seal["actor"]==digest(HERE/"rank_depth.py") and seal["ranks"]==digest(HERE/"ranks.json.gz")
    ranks=read(HERE/"ranks.json.gz")
    observations={};summaries={}
    for panel in SOURCES:
        observations[panel],summaries[panel]=panel_summary(panel,ranks[panel])
    for name,obj in (("per-query.json.gz",observations),("results.json.gz",summaries)):
        if args.verify:
            assert read(HERE/name)==obj
        else:
            write(HERE/name,obj)
    for p,r in summaries.items():
        a=r["overall"]
        print(p, {m:[round(v[k],5) for k in ("Recall@5","Recall@10","BCY@8000")] for m,v in a["metrics"].items()})
        print("guard minus history",a["guard_minus"]["history"]["metrics"]["Recall@5"])
