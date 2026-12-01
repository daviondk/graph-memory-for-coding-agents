"""Exact paired sign-flip sensitivity on repository totals for the two primary contrasts."""
import argparse
from collections import defaultdict
from itertools import product

from development import HERE, read, save


def compute(tag):
    rows=read(HERE/(tag+"-grades.json.gz"))
    res={}
    for arm in ("imports","search"):
        groups=defaultdict(list)
        for row in rows:
            rank=row["ranks"]
            groups[row["repo"]].append(int(0<rank["combined"]<=3)-int(0<rank[arm]<=3))
        totals=[sum(ds) for ds in groups.values()]
        observed=sum(totals)
        changes=[sum(d*s for d,s in zip(totals,signs,strict=True)) for signs in product((-1,1),repeat=len(totals))]
        p=sum(abs(d)>=abs(observed) for d in changes)/len(changes)
        loo={k:(observed-sum(v))/(len(rows)-len(v)) for k,v in groups.items()}
        res[arm]=dict(per_repo={k:dict(n=len(v),gain=sum(v)) for k,v in groups.items()},p_two_sided=p,
                      assignments=len(changes),leave_one_out=[min(loo.values()),max(loo.values())],
                      positive=sum(s>0 for s in totals),negative=sum(s<0 for s in totals),zero=totals.count(0))
    ranked=sorted(res,key=lambda k:res[k]["p_two_sided"])
    previous=0
    for i,k in enumerate(ranked):
        previous=max(previous,min(1,(len(ranked)-i)*res[k]["p_two_sided"]))
        res[k]["holm_two_sided"]=previous
    return res


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    res={t:compute(t) for t in ("development","external")}
    file=HERE/"inference.json"
    if args.verify:
        assert read(file)==res
    else:
        save(file,res)
    for t,arms in res.items():
        print(t,{k:{m:v[m] for m in ("positive","negative","zero","p_two_sided","holm_two_sided","leave_one_out")} for k,v in arms.items()})
