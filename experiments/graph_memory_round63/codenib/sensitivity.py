"""Descriptive project-weight and leave-one-project-out checks on the sealed per-query scores."""
import argparse
from collections import Counter, defaultdict
from statistics import mean
import random
from evaluate_codenib import PAIRS, quantile
from rank_codenib import HERE, read, write


def analyze():
    inputs=read(HERE/"inputs.json.gz");grades=read(HERE/"per-query.json.gz");ranks=read(HERE/"ranks.json.gz")
    report={"contrasts":{},"examples":{}}
    for a,b in PAIRS[:4]:
        by_repo=defaultdict(list)
        for q,x in inputs.items():
            by_repo[x["repo"]].append(grades[q][a]["Recall@5"]-grades[q][b]["Recall@5"])
        order=sorted(by_repo)
        avgs=[mean(by_repo[r]) for r in order]
        grouped_effects={r:sum(vs) for r,vs in by_repo.items()}
        total=sum(grouped_effects.values())
        rng=random.Random(63068);draws=sorted(mean(rng.choices(avgs,k=len(avgs))) for _ in range(10000))
        leave_out={r:(total-grouped_effects[r])/(len(inputs)-len(by_repo[r])) for r in order}
        report["contrasts"][a+"-"+b]=dict(project_macro=mean(avgs),project_macro_interval=[quantile(draws,.025),quantile(draws,.975)],
                                          positive=sum(v>0 for v in avgs),negative=sum(v<0 for v in avgs),zero=avgs.count(0),
                                          summed_gin=grouped_effects["gin-gonic/gin"],total=total,gin_fraction=grouped_effects["gin-gonic/gin"]/total,
                                          leave_one_repo_out=leave_out)
    gold=read(HERE/"source_audit"/"canonical.json.gz")
    # Illustrate one loss and one gain under both direct and path-adjusted comparators.
    for sign,label in ((-1,"loss"),(1,"gain")):
        for q,t in sorted(inputs.items()):
            if t["kind"] not in ("code2test","comment2context"):
                continue
            g=grades[q]
            if not all(sign*(g["path_history"]["Recall@5"]-g[m]["Recall@5"])>0 for m in ("path","native")):
                continue
            positions={}
            for f in gold[q]["gold_files"]:
                if f in t["paths"]:
                    i=t["paths"].index(f)
                    positions[f]={m:o.index(i)+1 for m,o in ranks[q].items()}
            report["examples"][label]=dict(q=q,repo=t["repo"],kind=t["kind"],anchors=t["anchors"],gold_positions=positions)
            break
    return report


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    res=analyze()
    if args.verify:
        assert res==read(HERE/"sensitivity.json")
    else:
        write(HERE/"sensitivity.json",res)
    for k,v in res["contrasts"].items():
        print(k,{name:x for name,x in v.items() if name!="leave_one_repo_out"},"without gin",v["leave_one_repo_out"]["gin-gonic/gin"])
