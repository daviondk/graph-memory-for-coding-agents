"""Independent ordinal/prefix-sum replay and exhaustive cold-label bounds for the fixed 10-file bands."""
import argparse
from itertools import accumulate,combinations
from statistics import mean
from evaluate_depth import targets
from rank_depth import CONTROLS, HERE, R63, VARIANTS, read, source, write

BUDGETS=(4000,8000,16000,32000)


def oracle(task,ring,ref):
    anchor_values=set(task["anchors"])
    fixed={i for i,p in enumerate(task["paths"]) if p in anchor_values}
    eligible=set(range(5))-fixed
    static=set(range(5))&fixed
    pool=[c for c in ring[:10] if c not in fixed]
    truth={r-1 for r in ref["gold_ranks"]}
    counts=[len((set(choice)|static)&truth)/ref["gold_size"] for choice in combinations(pool,len(eligible))]
    return [min(counts),max(counts)]


def score_direct(order,ref):
    pos={x:p for p,x in enumerate(order,1)}
    ranking=[pos[r-1] if r<=20 else r for r in ref["gold_ranks"]]
    k=ref["gold_size"]
    values={f"Recall@{cut}":sum(r<=cut for r in ranking)/k for cut in (1,5,10,20)}
    values["Hit@5"]=float(any(r<=5 for r in ranking))
    values["MRR"]=1/min(ranking) if ranking else 0
    lengths=[sum(ref["costs"][i]) if ref["costs"][i] else 0 for i in order]
    starts=list(accumulate(lengths,initial=0))[:-1]
    gold=set(ref["gold_ranks"])
    for cut in BUDGETS:
        hits=0
        for start,i in zip(starts,order,strict=True):
            c=ref["costs"][i]
            if c is not None and i+1 in gold and c[1] and start+c[0]<cut:
                hits+=1
        values[f"BCY@{cut}"]=hits/k
    return values


def run():
    ranks=read(HERE/"ranks.json.gz");scores=read(HERE/"per-query.json.gz")
    report={}
    for panel in ranks:
        tasks,old=source(panel)
        judgments=targets(panel)
        metrics=scores[panel]["metrics"]
        rank_checks=0;metric_checks=0;receipt_checks=0
        for q,t in tasks.items():
            r=ranks[panel][q]
            fixed={i for i,p in enumerate(t["paths"]) if p in set(t["anchors"])}
            for m,(s,f) in VARIANTS.items():
                priority=old[q][f]
                levels={v:(i//10,priority.index(v)) for i,v in enumerate(old[q][s]) if v not in fixed}
                stream=iter(sorted(levels,key=levels.get))
                assert r[m]==[i if i in fixed else next(stream) for i in range(20)]
                rank_checks+=1
            for m in CONTROLS:
                assert old[q][m]==r[m]
                rank_checks+=1
            for m,order in r.items():
                recomputed=score_direct(order,judgments[q])
                assert recomputed==metrics[q][m]
                metric_checks+=len(recomputed)
            if panel=="qwen8":
                off=judgments[q]["expected"]
            else:
                keys=("Recall@5","Recall@10","Recall@20","MRR",*[f"BCY@{b}" for b in BUDGETS])
                off=dict(zip(keys,judgments[q]["expected"],strict=True))
            assert all(abs(metrics[q]["native"][k]-v)<=1e-6 for k,v in off.items())
            receipt_checks+=len(off)
            assert oracle(t,old[q]["history"],judgments[q])==scores[panel]["bounds"][q]
        report[panel]=dict(rank_checks=rank_checks,metric_checks=metric_checks,published_baseline_checks=receipt_checks,
                           exact_extrema_by_enumeration=len(tasks))
    # Compare independently extracted initial-release token counts with the v2 corpus on accidentally shared addresses.
    cn,_=source("codenib");qw,_=source("qwen8")
    cl=targets("codenib");ql=targets("qwen8")
    common=same=different=0
    for q,r in qw.items():
        p=cn[q]
        assert (r["base"],r["repo"])==(p["base"],p["repo"])
        costs=dict(zip(p["paths"],cl[q]["costs"],strict=True))
        for name,value in zip(r["paths"],ql[q]["costs"],strict=True):
            if name in costs:
                common+=1
                same+=costs[name]==value
                different+=costs[name]!=value
    report["cross_release_lengths"]=dict(common=common,identical=same,different=different)
    return report


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    res=run()
    if args.verify:
        assert res==read(HERE/"audit.json")
    else:
        write(HERE/"audit.json",res)
    print(res)
