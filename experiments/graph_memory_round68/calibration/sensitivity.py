"""Additional exact repo sign-flip sensitivity for the prespecified primary contrast."""
from fractions import Fraction
from itertools import product
from collections import defaultdict
import argparse
from prepare_dev import HERE,read,write

def main(verify):
    cases=read(HERE/"per-query.json.gz")
    report={}
    for tag in ("base4","base06","oko_mean"):
        ts=("oko1","oko2","oko3") if tag=="oko_mean" else (tag,)
        grouped=defaultdict(list)
        for q,first in cases[ts[0]].items():
            dx=[]
            for t in ts:
                scores=cases[t][q]["scores"]
                a,b=(Fraction(scores[m]["Recall@5"]).limit_denominator(10000) for m in ("learned_graph","learned_path"))
                dx.append(a-b)
            grouped[first["repo"]].append(sum(dx)/len(dx))
        ds={k:sum(v) for k,v in grouped.items()};active=[v for v in ds.values() if v]
        observed=abs(sum(active))
        extremes=sum(abs(sum(s*d for s,d in zip(signs,active)))>=observed for signs in product((-1,1),repeat=len(active)))
        leave=[float((sum(ds.values())-d)/(181-len(grouped[k]))) for k,d in ds.items()]
        report[tag]=dict(projects=len(grouped),positive=sum(v>0 for v in active),negative=sum(v<0 for v in active),
                         zero=len(grouped)-len(active),sign_flip_p=extremes/(2**len(active)),
                         leave_one_repo_out_range=[min(leave),max(leave)])
    f=HERE/"sensitivity.json"
    if verify:
        assert report==read(f)
    else:
        write(f,report)
    print(report)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
