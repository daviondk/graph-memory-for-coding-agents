"""Evaluate forecasts; cluster both agents and all tool actions of each issue together."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import random
from statistics import mean

from predict import HERE, OLD, RULES, SEARCH, read, save


def scores(rank):
    return {"hit1":int(0<rank<=1),"hit3":int(0<rank<=3),"hit5":int(0<rank<=5),
            "mrr":1/rank if rank else 0,"pool":int(rank>0)}


@lru_cache(maxsize=None)
def draws(n):
    rng=random.Random(65066)
    return [rng.choices(range(n),k=n) for _ in range(10000)]


def percentile(values,p):
    x=sorted(values)
    i=(len(x)-1)*p
    j=int(i)
    return x[j]+(x[min(j+1,len(x)-1)]-x[j])*(i-j)


def contrast(rows,arm,control,cluster=None):
    if not rows:
        return {}
    by=defaultdict(list)
    for r in rows:
        d=int(0<r["ranks"][arm]<=3)-int(0<r["ranks"][control]<=3)
        by[r[cluster or "repo"]].append(d)
    vals=[v for xs in by.values() for v in xs]
    out=dict(delta=mean(vals),wins=vals.count(1),losses=vals.count(-1),ties=vals.count(0))
    if cluster:
        names=sorted(by)
        n=[len(by[k]) for k in names]
        sums=[sum(by[k]) for k in names]
        boot=[sum(sums[i] for i in take)/sum(n[i] for i in take) for take in draws(len(by))]
        out.update(ci=[percentile(boot,.025),percentile(boot,.975)],
                   cluster_mean=mean(mean(v) for v in by.values()),
                   by_cluster={k:dict(n=len(by[k]),delta=mean(by[k])) for k in names})
    return out


def evaluate(tag):
    events=read(HERE/"events.json.gz" if tag=="transfer" else OLD/"events.json.gz")
    forecasts=read(HERE/(tag+"-forecasts.json.gz"))
    lookup={(r["issue"],r["actor"]):r["events"] for r in events if "events" in r}
    rows=[]
    for trace in forecasts:
        key=trace["issue"],trace["actor"]
        seen=set()
        actions=lookup[key]
        for i,(ev,f) in enumerate(zip(actions,trace["forecasts"],strict=True)):
            if ev[0] not in ("open","window"):
                continue
            target=ev[1]
            if ev[0]=="open" and f["current"] is not None and target!=f["current"]:
                orders=f["orders"]
                assert all(len(v)==len(set(v)) and f["current"] not in v for v in orders.values())
                assert orders["fill"][:len(orders["recency"])]==orders["recency"]
                rs={a:o.index(target)+1 if target in o else 0 for a,o in orders.items()}
                assert target not in seen or rs["fill"]==rs["recency"]>0
                rows.append(dict(issue=key[0],actor=key[1],repo=trace["repo"],step=i,novel=target not in seen,
                                 fresh=f["fresh"],immediate=actions[i-1][0] in SEARCH,ranks=rs))
            seen.add(target)
    scopes={"all":rows,"novel":[r for r in rows if r["novel"]],"repeat":[r for r in rows if not r["novel"]],
            "multiple_fresh":[r for r in rows if r["fresh"]>=2],
            "nonempty_fresh":[r for r in rows if r["fresh"]],"immediate":[r for r in rows if r["immediate"]]}
    for actor in sorted({r["actor"] for r in rows}):
        scopes[actor]=[r for r in rows if r["actor"]==actor]
    output={}
    for k,sub in scopes.items():
        means={a:{m:mean(scores(r["ranks"][a])[m] for r in sub) for m in scores(0)} for a in RULES} if sub else {}
        pairs=[("fresh_first",a) for a in RULES if a!="fresh_first"]+[("fill","recency"),("protect_one","recency")]
        output[k]=dict(n=len(sub),issues=len({r["issue"] for r in sub}),repos=len({r["repo"] for r in sub}),
                       means=means,contrasts={a+"-"+b:contrast(sub,a,b,"repo" if k=="all" else None) for a,b in pairs})
        if k=="all":
            output[k]["by_issue"]={a+"-"+b:contrast(sub,a,b,"issue") for a,b in pairs}
    if tag=="r61":
        assert len(rows)==265 and sum(0<r["ranks"]["recency"]<=1 for r in rows)==109
        assert sum(0<r["ranks"]["immediate"]<=1 for r in rows)==132
    return rows,output


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify",action="store_true")
    args=p.parse_args()
    for tag in ("transfer","r61"):
        trials,results=evaluate(tag)
        for name,value in ((tag+"-trials.json.gz",trials),(tag+"-results.json.gz",results)):
            if args.verify:
                assert value==read(HERE/name)
            else:
                save(HERE/name,value)
        panel=results["all"]
        print(tag,panel["n"],panel["repos"],{a:round(v["hit3"]*panel["n"]) for a,v in panel["means"].items()})
        print([(a, round(panel["contrasts"][a]["delta"]*100,2),[round(x*100,2) for x in panel["contrasts"][a]["ci"]]) for a in ("fresh_first-recency","fresh_first-stale_first","fresh_first-immediate","fill-recency")])
