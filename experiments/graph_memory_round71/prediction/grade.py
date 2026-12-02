"""Paired next-file evaluation using frozen ranks and a repository-cluster bootstrap."""
from collections import Counter, defaultdict
import math
import random
import sys
from predict import HERE, panels, read, save

POLICIES = ("raw", "cap", "reversed_cap", "mean", "search_mru", "read_mru", "read_first", "read_raw", "read_cap")


def percentile(nums, q):
    ix = (len(nums)-1)*q
    a = int(ix)
    return nums[a] + (nums[min(a+1,len(nums)-1)]-nums[a])*(ix-a)


def summary(rows):
    if not rows:
        return dict(n=0)
    metrics = {}
    for method in POLICIES:
        hits = [r["ranks"][method] for r in rows]
        metrics[method] = {f"hit{k}":sum(0 < rank <= k for rank in hits) for k in (1,3,5)}
        metrics[method]["mrr"] = sum(1/rank for rank in hits if rank)/len(hits)
    clusters = defaultdict(list)
    wins = losses = 0
    for row in rows:
        a, b = [0 < row["ranks"][mode] <= 3 for mode in ("cap","raw")]
        wins += a and not b
        losses += b and not a
        clusters[row["repo"]].append(int(a)-int(b))
    counts = [(sum(values),len(values)) for _, values in sorted(clusters.items())]
    rng = random.Random(71031)
    boot = []
    for _ in range(2000):
        sampled = rng.choices(counts,k=len(counts))
        boot.append(sum(d for d,_ in sampled)/sum(n for _,n in sampled))
    boot.sort()
    return dict(n=len(rows), tasks=len({r["unit"] for r in rows}), repos=len(counts),
                eligible_search_targets=sum(r["ranks"]["raw"]>0 for r in rows), metrics=metrics,
                changed_order=sum(r["order_changed"] for r in rows), changed_set=sum(r["set_changed"] for r in rows),
                wins=wins,losses=losses,ties=len(rows)-wins-losses,risk_difference=(wins-losses)/len(rows),
                interval=[percentile(boot,.025),percentile(boot,.975)])


def measure():
    records, summaries = {},{}
    for name, bank in panels():
        predictions = read(HERE/(name+".json.gz"))
        counts = Counter()
        rows = []
        for sid, v in bank.items():
            for s,e,target,ok in v["reads"]:
                counts["all_calls"]+=1
                row = predictions[sid][str(s)]
                if not ok or target is None:
                    counts["unsuccessful_or_unknown"]+=1
                elif "exclude" in row:
                    counts[row["exclude"]]+=1
                elif target == row["current"]:
                    counts["same_file"]+=1
                else:
                    orders = row["orders"]
                    ranks = {k: (o.index(target)+1 if target in o else 0) for k,o in orders.items()}
                    topa,topb = orders["cap"][:3],orders["raw"][:3]
                    rows.append(dict(session=sid,unit=v["unit"],repo=v["repo"],step=s,target=target,
                                     ranks=ranks,order_changed=topa!=topb,set_changed=set(topa)!=set(topb),
                                     nontrivial=row["nontrivial"]))
                    counts["evaluated"]+=1
        assert counts["all_calls"]==sum(n for k,n in counts.items() if k!="all_calls")
        strata = dict(all=rows, nontrivial=[r for r in rows if r["nontrivial"]],
                      different_sets=[r for r in rows if r["set_changed"]])
        summaries[name] = dict(counts=counts, strata={k:summary(vs) for k,vs in strata.items()})
        records[name] = rows
    return summaries,records


if __name__ == "__main__":
    verify = "--verify" in sys.argv
    res,raw = measure()
    save(HERE/"results.json",res,verify)
    save(HERE/"per-read.json.gz",raw,verify)
    for n,v in res.items():
        s=v["strata"]["all"]
        print(n, v["counts"],{m:score["hit3"] for m,score in s["metrics"].items()},s["wins"],s["losses"],s["interval"])
