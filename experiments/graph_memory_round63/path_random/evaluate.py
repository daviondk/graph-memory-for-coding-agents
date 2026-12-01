"""Conditional Monte Carlo reference with synchronized blocks; exact integer comparisons on tied recalls."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
from math import ceil, floor, lcm
from statistics import fmean

from predict import FIRST, HERE, INPUT, LAST, digest, read, write


def quant(values,p):
    x=(len(values)-1)*p
    return values[floor(x)]+(x-floor(x))*(values[ceil(x)]-values[floor(x)])


def summarize(observed,draws,denominator):
    tail=sum(v>=observed for v in draws)
    values=sorted(v/denominator for v in draws)
    real=observed/denominator
    return dict(observed=real,null_mean=fmean(values),observed_minus_null=real-fmean(values),
                null_median=quant(values,.5),null_95=[quant(values,.025),quant(values,.975)],
                null_min=values[0],null_max=values[-1],n_ge=tail,mc_p_right=(1+tail)/(1+len(draws)))


def evaluate():
    seal=read(HERE/"seal.json")
    for f in ("predict.py","PROTOCOL_RU.md","predictions.bin.gz","manifest.json.gz"):
        assert seal[f]==digest(HERE/f)
    assert seal["inputs"]==digest(INPUT) and seal["path_similarity_code"]==digest(HERE.parent/"path_control/rank.py")
    raw=gzip.decompress((HERE/"predictions.bin.gz").read_bytes())
    m=read(HERE/"manifest.json.gz")
    ids=m["tasks"]
    data=read(INPUT)
    truthfile=HERE.parent/"dense_transfer/labels.json.gz"
    assert digest(truthfile)=="d19be91d37d9c3ada14d3095a8252166daf31dae2f7c1d755a887c952614f73d"
    labels=read(truthfile)["observations"]
    original=read(HERE.parent/"path_control/ranks.json.gz")
    assert len(raw)==len(ids)*5*(LAST-FIRST+1)
    real_orders=m["initial"]
    assert all(original[q]["path_history"][:5]==real_orders[i] for i,q in enumerate(ids))
    unit=lcm(*(x["gold_size"] for x in labels.values()))
    scores=[[unit//labels[q]["gold_size"] if i in labels[q]["inside"] else 0 for i in range(20)] for q in ids]
    repos=sorted(set(x["repo"] for x in data.values()))
    ri=[repos.index(data[q]["repo"]) for q in ids]
    counts=[ri.count(i) for i in range(len(repos))]
    macro_unit=lcm(*counts)
    def project_score(by_repo):
        return sum(v*(macro_unit//n) for v,n in zip(by_repo,counts))
    def sums(ranks):
        totals=[0]*len(repos)
        for i,ranking in enumerate(ranks):
            totals[ri[i]]+=sum(scores[i][j] for j in ranking)
        return totals
    real=sums(real_orders)
    real_sets=[frozenset(s) for s in real_orders]
    projected=[]
    changed_sets=[0]*len(ids)
    n=len(ids)
    for k in range(LAST-FIRST+1):
        block=raw[k*n*5:(k+1)*n*5]
        vectors=[block[j:j+5] for j in range(0,len(block),5)]
        assert all(len(set(s))==5 and max(s)<20 for s in vectors)
        changes=[frozenset(row)!=baseline for row,baseline in zip(vectors,real_sets)]
        changed_sets=[a+b for a,b in zip(changed_sets,changes)]
        projected.append(dict(seed=FIRST+k,project_units=sums(vectors),changed_top5_sets=sum(changes),
                              sha256_top5_by_id=sha256(block).hexdigest()))
    draws=[r["project_units"] for r in projected]
    query_result=summarize(sum(real),[sum(s) for s in draws],n*unit)
    macro_result=summarize(project_score(real),[project_score(s) for s in draws],len(repos)*unit*macro_unit)
    summaries={}
    leave_one={}
    for i,repo in enumerate(repos):
        summaries[repo]=dict(n=counts[i],**summarize(real[i],[s[i] for s in draws],counts[i]*unit))
        leave_one[repo]=summarize(sum(real)-real[i],[sum(s)-s[i] for s in draws],(n-counts[i])*unit)
    record=dict(repo_order=repos,repo_counts=counts,query_score_unit=unit,observed_repo_units=real,draws=projected,
                per_query_changed_counts=dict(zip(ids,changed_sets)))
    result=dict(n=n,projects=len(repos),query_weighted=query_result,equal_project=macro_result,
                projects_detail=summaries,leave_one_project_out=leave_one,
                n_draws_changing_at_least_one_top5=sum(r["changed_top5_sets"]>0 for r in projected),
                n_queries_changed_at_least_once=sum(v>0 for v in changed_sets),
                changed_query_set_fraction=sum(changed_sets)/(len(draws)*n),
                draw_changed_sets_minmax=[min(r["changed_top5_sets"] for r in projected),max(r["changed_top5_sets"] for r in projected)],
                effective_blocks={k:v for k,v in m.items() if k.startswith("n_")})
    return record,result


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    record,result=evaluate()
    for f,obj in (("draws.json.gz",record),("results.json",result)):
        if args.verify:
            assert read(HERE/f)==obj
        else:
            write(HERE/f,obj)
    print(result["query_weighted"],result["equal_project"])
