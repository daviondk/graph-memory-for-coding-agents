"""Join pre-turn forecasts and post-action targets only for grading."""
import random
from collections import Counter,defaultdict
from common import HERE, SEARCH, digest, read, write

METHODS = ("mru","immediate","search_only","search_first","linear","history","reverse")


def summarize(items):
    result = {}
    for method in (*METHODS,"ceiling"):
        ranks = [r["rank"][method] for r in items]
        sizes = [r["size"][method] for r in items]
        result[method] = dict(hit1=sum(v == 1 for v in ranks),hit3=sum(0<v<=3 for v in ranks),available=sum(v>0 for v in ranks),
                              mrr=sum(1/v for v in ranks if v)/len(ranks) if ranks else None,
                              total_candidates=sum(sizes),presented_top3_slots=sum(min(3,k) for k in sizes))
    return dict(n=len(items),tasks=len({r["issue"] for r in items}),traces=len({(r["issue"],r["actor"]) for r in items}),methods=result)


def paired(rows,a,b):
    # All 54 source tasks are resampling units. Unrepresented tasks contribute zero events.
    groups=defaultdict(list)
    for r in rows:
        groups[r["issue"]].append(int(r["rank"][a]==1)-int(r["rank"][b]==1))
    blocks = [(sum(values),len(values)) for values in groups.values()]
    all_issues = {r["issue"] for r in read(HERE/"events.json.gz")}
    blocks += [(0,0)]*(len(all_issues)-len(groups))
    rng = random.Random(61331)
    boot = []
    for _ in range(20000):
        s = rng.choices(blocks,k=len(blocks))
        denominator = sum(n for d,n in s)
        if denominator:
            boot.append(100*sum(d for d,n in s)/denominator)
    boot.sort()
    changes=Counter(v for values in groups.values() for v in values)
    tasks=Counter((sum(v)>0)-(sum(v)<0) for v in groups.values())
    return dict(wins=changes[1],losses=changes[-1],ties=changes[0],tasks_up=tasks[1],tasks_down=tasks[-1],
                tasks_tied=len(all_issues)-tasks[1]-tasks[-1],diff_pp=100*(changes[1]-changes[-1])/len(rows),
                task_boot95_pp=[boot[int(.025*len(boot))-1],boot[int(.975*len(boot))-1]])


def build():
    assert all(digest(HERE/n)==h for n,h in read(HERE/"predictions-seal.json").items())
    records=[]
    for t,forecast in zip(read(HERE/"events.json.gz"),read(HERE/"predictions.json.gz"),strict=True):
        visited=set()
        for i,(event,pred) in enumerate(zip(t["events"],forecast,strict=True)):
            if event[0] not in ("open","window"):
                continue
            target=event[1]
            if event[0]=="open" and pred["previous"] is not None and pred["previous"]!=target:
                rank,size={},{}
                for m in (*METHODS,"ceiling"):
                    rr=pred[m]
                    assert len(rr)==len(set(rr)) and pred["previous"] not in rr
                    rank[m]=rr.index(target)+1 if target in rr else 0
                    size[m]=len(rr)
                records.append(dict(issue=t["issue"],actor=t["actor"],at=i,previous=pred["last"],
                                    new=target not in visited,rank=rank,size=size))
            visited.add(target)
    assert len(records)==265 and sum(r["new"] for r in records)==131
    panels={"all":records,"first_open":[r for r in records if r["new"]],"revisit":[r for r in records if not r["new"]],
            "after_search":[r for r in records if r["previous"] in SEARCH],"other_prefix":[r for r in records if r["previous"] not in SEARCH]}
    for s in SEARCH:
        panels["after_"+s]=[r for r in records if r["previous"]==s]
    for actor in {r["actor"] for r in records}:
        panels[actor]=[r for r in records if r["actor"]==actor]
    return {"results.json":dict(panels={k:summarize(s) for k,s in panels.items()},
                                paired_top1={b:paired(records,"immediate",b) for b in ("mru","reverse","search_first","linear","history")}),
            "scored.json.gz":records}


if __name__=="__main__":
    write(build())
