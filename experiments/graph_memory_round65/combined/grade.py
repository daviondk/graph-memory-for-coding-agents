"""Grade the same-pool insertions and check both original structural baselines per query."""
import argparse
from collections import defaultdict
from functools import lru_cache
import random
from statistics import mean

from development import HERE, ROUND, read, save
from policy import after, variants


def join(tag):
    rows=read(HERE/(tag+"-predictions.json.gz"))
    if tag=="development":
        labels=read(ROUND/"navigation/protect/ranks.json.gz")
        for r in labels:
            q=f"{r['session']}/{r['episode']}/{r['step']}"
            yield q,rows[q],r["ranks"][0],r["ranks"][2],r["novel"],r["session"]
    else:
        labels=read(ROUND/"navigation/replication/ranks.json.gz")
        target_steps={(r["issue"],r["actor"],r["source_step"]):r["target_step"] for r in read(ROUND/"navigation/replication/labels.json.gz")}
        prior={(r["issue"],r["actor"],r["step"]):r for r in read(ROUND/"transfer/transfer-trials.json.gz")}
        used=set()
        for r in labels:
            ident=r["issue"],r["actor"],r["source_step"]
            step=target_steps[ident]
            key=ident[:2]+(step,)
            if key not in prior:
                continue
            q=f"{r['issue']}/{r['actor']}/{step}"
            assert rows[q]["source"]==r["source_step"] and prior[key]["novel"]==r["novel"]
            used.add(key)
            yield q,rows[q],r["ranks"][2],r["ranks"][4],r["novel"],r["issue"]
        assert used==set(prior) and len(labels)==len(prior)==179


@lru_cache(maxsize=None)
def draws(n):
    rng=random.Random(65078)
    return [rng.choices(range(n),k=n) for _ in range(10000)]


def effect(rows,other,cluster):
    groups=defaultdict(list)
    for row in rows:
        hit=lambda a:int(0<row["ranks"][a]<=3)
        groups[row[cluster]].append(hit("combined")-hit(other))
    order=sorted(groups)
    dx=[sum(groups[k]) for k in order]
    ns=[len(groups[k]) for k in order]
    vals=[z for k in order for z in groups[k]]
    boot=sorted(sum(dx[i] for i in take)/sum(ns[i] for i in take) for take in draws(len(ns)))
    def quant(p):
        t=p*(len(boot)-1)
        j=int(t)
        return boot[j]+(boot[min(j+1,len(boot)-1)]-boot[j])*(t-j)
    return dict(delta=mean(vals),wins=vals.count(1),losses=vals.count(-1),ties=vals.count(0),
                ci=[quant(.025),quant(.975)],mean_per_cluster=mean(sum(v)/len(v) for v in groups.values()))


def evaluate(tag):
    rows=[]
    for q,r,original,reference,novel,unit in join(tag):
        ranks={k:after(original,r["keep"],insert) for k,insert in variants(r).items()}
        assert ranks["imports"]==reference
        if not novel:
            assert len(set(ranks.values()))==1
        rows.append(dict(q=q,repo=r["repo"],unit=unit,novel=novel,has_import=bool(r["imports"]),
                         has_search=bool(r["search"]),ranks=ranks))
    cuts={"all":rows,"novel":[r for r in rows if r["novel"]],"repeat":[r for r in rows if not r["novel"]]}
    for i in (0,1):
        for j in (0,1):
            cuts[f"import{i}_search{j}"]=[r for r in rows if r["has_import"]==bool(i) and r["has_search"]==bool(j)]
    summaries={}
    for k,sub in cuts.items():
        means={}
        if sub:
            for a in sub[0]["ranks"]:
                rx=[r["ranks"][a] for r in sub]
                means[a]={"mrr":mean(1/r if r else 0 for r in rx),
                          **{f"hit{n}":sum(0<r<=n for r in rx) for n in (1,3,5)}}
        summaries[k]=dict(n=len(sub),metrics=means)
    out={"cuts":summaries}
    for cluster in (("repo","unit") if tag=="external" else ("repo",)):
        out[cluster]={control:effect(rows,control,cluster) for control in ("base","imports","search","placebo","import_first")}
    return rows,out


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    for tag in ("development","external"):
        rows,summary=evaluate(tag)
        for f,v in ((tag+"-grades.json.gz",rows),(tag+"-results.json",summary)):
            path=HERE/f
            if args.verify:
                assert read(path)==v
            else:
                save(path,v)
        print(tag,{k:v["hit3"] for k,v in summary["cuts"]["all"]["metrics"].items()})
        print([(k,v["wins"],v["losses"],[round(x*100,2) for x in v["ci"]]) for k,v in summary["repo"].items()])
