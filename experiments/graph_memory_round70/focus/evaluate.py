"""Grade the already published pre-read probabilities and rankings."""
from collections import Counter, defaultdict
from functools import lru_cache
from math import log
from random import Random
from statistics import mean

from iofiles import HERE, digest, read, store

PRIMARY = "updated_drop"
MATCHED = "equal_drop"


def observations(bank, forecasts):
    records, truth = {}, {}
    for panel,streams in bank.items():
        rows = []
        truth[panel] = {}
        for sid,ep in streams.items():
            previous = None
            visited = set()
            for step,end,p,kind in ep["rs"]:
                if previous is not None and previous!=p:
                    pred = forecasts[panel][sid][str(step)]
                    base = pred["orders"]["background"]
                    assert previous not in base and len(base)==len(set(base))
                    key = f"{sid}/{step}"
                    truth[panel][key] = p
                    ranks = {k:order.index(p)+1 if p in order else 0 for k,order in pred["orders"].items()}
                    obs = base.index(p) if p in base else len(base)
                    nll = {k:-log(v[obs]) for k,v in pred["probabilities"].items()}
                    assert all(abs(sum(v)-1)<1e-10 for v in pred["probabilities"].values())
                    changes = {k:set(v[:3])!=set(pred["orders"][PRIMARY][:3]) for k,v in pred["orders"].items()}
                    rows.append(dict(key=key,step=step,repo=ep["repo"],unit=ep["unit"],trace=ep["origin"],kind=kind,
                                     novel=p not in visited, pool=len(base),available=p in base,searches=pred["searches"],
                                     competing=pred["competing"],unequal_weights=pred["unequal_weights"],changed=changes,ranks=ranks,nll=nll))
                previous = p
                visited.add(p)
        records[panel]=rows
    return records,truth


def hit(r,k):
    return int(0<r<=k)


@lru_cache(maxsize=256)
def draws(n):
    rng = Random(700414)
    return [rng.choices(range(n),k=n) for _ in range(10000)]


def interval(xs):
    xs=sorted(xs)
    def quant(p):
        ix=(len(xs)-1)*p
        i=int(ix)
        return xs[i]+(ix-i)*(xs[min(i+1,len(xs)-1)]-xs[i])
    return [quant(.025),quant(.975)]


def paired(rows,a,b):
    if not rows:return None
    effects=defaultdict(list)
    for r in rows:
        effects[r["repo"] or r["trace"]].append(hit(r["ranks"][a],3)-hit(r["ranks"][b],3))
    blocks=sorted(effects)
    counts=[len(effects[z]) for z in blocks]
    sums=[sum(effects[z]) for z in blocks]
    ds=[d for group in effects.values() for d in group]
    ci=None if len(blocks)<2 else interval([sum(sums[i] for i in ix)/sum(counts[i] for i in ix) for ix in draws(len(blocks))])
    return dict(delta=mean(ds),win=ds.count(1),lose=ds.count(-1),tie=ds.count(0),ci=ci,clusters=len(effects),
                changed_top3_sets=sum(r["changed"][b] for r in rows) if a==PRIMARY else None)


def summarize(rows,full):
    if not rows:return {"n":0}
    out=dict(n=len(rows),projects=len({r["repo"] for r in rows if r["repo"]}),tasks=len({r["unit"] for r in rows}),
             traces=len({r["trace"] for r in rows}),available=sum(r["available"] for r in rows),novel=sum(r["novel"] for r in rows),
             with_search=sum(r["searches"]>0 for r in rows),competing=sum(r["competing"] for r in rows),
             unequal_weights=sum(r["unequal_weights"] for r in rows))
    metrics = {}
    for name in rows[0]["ranks"]:
        rs=[x["ranks"][name] for x in rows]
        metrics[name]={f"hit{k}":sum(hit(r,k) for r in rs) for k in (1,3,5)}
        metrics[name]["mrr"]=mean(1/r if r else 0 for r in rs)
        if name in rows[0]["nll"]:
            metrics[name]["mean_nll"]=mean(r["nll"][name] for r in rows)
    out["metrics"]=metrics
    out["paired"]={MATCHED:paired(rows,PRIMARY,MATCHED)}
    if full:
        out["paired"].update({arm:paired(rows,PRIMARY,arm) for arm in metrics if arm not in (PRIMARY,MATCHED)})
    return out


if __name__=="__main__":
    assert all(digest(HERE/n)==h for n,h in read(HERE/"prediction-seal.json").items())
    records,truth=observations(read(HERE/"streams.json.gz"),read(HERE/"predictions.json.gz"))
    assert len(records["lite"])==528
    assert sum(r["kind"]=="open" for r in records["swe_agent"])==175
    result={}
    for panel,rows in records.items():
        cuts={"all":rows,"novel":[r for r in rows if r["novel"]],"repeat":[r for r in rows if not r["novel"]],
              "with_search":[r for r in rows if r["searches"]],"no_search":[r for r in rows if not r["searches"]],
              "competing":[r for r in rows if r["competing"]]}
        if panel=="swe_agent":cuts["explicit_open"]=[r for r in rows if r["kind"]=="open"]
        result[panel]={k:summarize(v,k in ("all","explicit_open")) for k,v in cuts.items()}
    for name,val in (("results.json",result),("observed.json.gz",truth),("per_read.json.gz",records)):
        store(HERE/name,val)
