"""Post-result sensitivity: total gain, project-macro estimand and two-contrast multiplicity."""
import argparse
from collections import defaultdict
import random
from statistics import fmean

from evaluate import compare, quant
from rank import HERE, INPUT, read, write


def intervals(ids,inputs,graded,ranks,a,b,metric):
    groups=defaultdict(list)
    for q in ids:
        groups[inputs[q]["repo"]].append(graded[q][a][metric]-graded[q][b][metric])
    parts=[(sum(vs),len(vs)) for _,vs in sorted(groups.items())]
    deltas=[graded[q][a][metric]-graded[q][b][metric] for q in ids]
    rng=random.Random(63068)
    query_weighted=[]
    project_weighted=[]
    for _ in range(10000):
        sample=rng.choices(parts,k=len(parts))
        query_weighted.append(sum(s for s,n in sample)/sum(n for s,n in sample))
        project_weighted.append(fmean(s/n for s,n in sample))
    def bands(values):
        values.sort()
        return dict(ci95=[quant(values,.025),quant(values,.975)],
                    ci97_5=[quant(values,.0125),quant(values,.9875)])
    result=dict(query_mean=fmean(deltas),macro_mean=fmean(s/n for s,n in parts),
                query_mean_resample_projects=bands(query_weighted),macro_mean_resample_projects=bands(project_weighted),
                win=sum(d>0 for d in deltas),loss=sum(d<0 for d in deltas),tie=sum(d==0 for d in deltas))
    if metric=="Recall@5":
        base=compare(ids,inputs,graded,ranks,a,b,False)
        result["changed_sets"]=base["changed_sets"]
        result["project_wtl"]=base["project_wtl"]
        result["sign_p"]=base["sign_p_two_sided"]
        if b in ("path","path_reassigned"):
            result["sign_p_bonferroni_two"]=min(1.,2*result["sign_p"])
    return result


def run():
    data=read(INPUT)
    ranks=read(HERE/"ranks.json.gz")
    graded=read(HERE/"per-query.json.gz")
    ids=sorted(data)
    combos={}
    for m in ("native","path","path_reassigned"):
        combos["path_history-"+m]={k:intervals(ids,data,graded,ranks,"path_history",m,k)
                                   for k in ("Recall@5","Recall@10","MRR","Recall@20")}
    return combos


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    outcomes=run()
    if args.verify:
        assert outcomes==read(HERE/"sensitivity.json")
    else:
        write(HERE/"sensitivity.json",outcomes)
    print("Computed supplementary paired and project-macro estimates from the immutable forecasts.")
