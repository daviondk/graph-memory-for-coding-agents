"""Grade the frozen address predictions against the actual next distinct Read."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import random
from statistics import mean

from project import HERE, OLD, RULES, rank, read, write


def metrics(r):
    return dict(hit1=int(0 < r <= 1), hit3=int(0 < r <= 3), hit5=int(0 < r <= 5),
                mrr=1/r if r else 0, pool=int(bool(r)))


@lru_cache(maxsize=None)
def draws(n):
    rng = random.Random(65031)
    return [rng.choices(range(n), k=n) for _ in range(10000)]


def interval(xs):
    xs = sorted(xs)
    def quant(p):
        t = p*(len(xs)-1)
        j = int(t)
        return xs[j] + (xs[min(len(xs)-1,j+1)]-xs[j])*(t-j)
    return [quant(.025), quant(.975)]


def group(rows, primary=False):
    if not rows:
        return {"n":0}
    out = dict(n=len(rows), sources=Counter(r["repo"] for r in rows),
               means={a:{k:mean(metrics(r["ranks"][a])[k] for r in rows)
                         for k in metrics(0)} for a in RULES})
    results = {}
    for control in ("recency", "last_list", "recent_union", "reset", "votes", "singleton"):
        by_repo = defaultdict(list)
        for row in rows:
            d = metrics(row["ranks"]["fractional"])["hit3"] - metrics(row["ranks"][control])["hit3"]
            by_repo[row["repo"]].append(d)
        ds = [x for repo in by_repo.values() for x in repo]
        obs = dict(delta=mean(ds),wins=ds.count(1),losses=ds.count(-1),ties=ds.count(0),
                   changed_top3=sum(r["changed_top3"][control] for r in rows))
        if primary:
            groups = sorted(by_repo)
            ns = [len(by_repo[k]) for k in groups]
            sums = [sum(by_repo[k]) for k in groups]
            boot = [sum(sums[i] for i in ids)/sum(ns[i] for i in ids) for ids in draws(len(groups))]
            obs.update(ci=interval(boot), repo_deltas={k:mean(by_repo[k]) for k in groups})
        results[control] = obs
    out["fractional_vs"] = results
    return out


def evaluate():
    x,y,ranks = [read(HERE/p) for p in ("actor-inputs.json.gz","targets.json.gz","ranks.json.gz")]
    assert x.keys() == ranks.keys() == y.keys()
    reference = {(a["session"],a["episode"],a["position"]):a for a in read(OLD/"ranks.json.gz")}
    rows = []
    for q,r in x.items():
        methods, answer = ranks[q], y[q]
        assert methods == rank(r)
        rr = {a:order.index(answer)+1 if answer in order else 0 for a,order in methods.items()}
        sid,ep,t = q.split("/")
        prior = reference[sid,int(ep),int(t)]
        assert prior["ranks"][0] == rr["recency"] and prior["repo"] == r["repo"]
        ev = r["events"]
        sizes = [len(e["paths"]) for e in ev]
        assert len(ev)<=3 and all(0<s<=20 for s in sizes)
        paths = {p for e in ev for p in e["paths"]}
        rows.append(dict(q=q,repo=r["repo"],novel=answer not in r["recency"],events=len(ev),
                         read_again=bool(prior["repeat"]), fresh=any(e["fresh"] for e in ev),
                         occurrences=sum(sizes), distinct_paths=len(paths), in_search=answer in paths,
                         multi_supported=sum(answer in e["paths"] for e in ev)>=2,
                         changed_top3={a:set(methods[a][:3])!=set(methods["fractional"][:3]) for a in RULES},
                         ranks=rr))
    assert all(r["novel"] != r["read_again"] for r in rows)
    cuts = {"all":rows,"novel":[r for r in rows if r["novel"]],"repeat":[r for r in rows if not r["novel"]],
            "with_search":[r for r in rows if r["events"]],"no_search":[r for r in rows if not r["events"]],
            "fresh_search":[r for r in rows if r["fresh"]],"multi_list":[r for r in rows if r["events"]>=2]}
    results = {k:group(v,k=="all") for k,v in cuts.items()}
    accounting = dict(n=len(rows),search_support=sum(r["in_search"] for r in rows),
                      search_support_novel=sum(r["in_search"] and r["novel"] for r in rows),
                      repeated_support=sum(r["multi_supported"] for r in rows),
                      address_occurrences=sum(r["occurrences"] for r in rows),
                      max_address_occurrences=max(r["occurrences"] for r in rows),
                      total_distinct_across_decisions=sum(r["distinct_paths"] for r in rows),
                      events_histogram=dict(sorted(Counter(str(r["events"]) for r in rows).items())))
    return rows,dict(scopes=results, accounting=accounting)


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    rows,result=evaluate()
    for name,value in (("per-query.json.gz",rows),("results.json",result)):
        if args.verify:
            assert read(HERE/name)==value
        else:
            write(name,value)
    for k,g in result["scopes"].items():
        print(k,g["n"],{a:round(g["means"][a]["hit3"],4) for a in RULES})
    print(result["accounting"])
