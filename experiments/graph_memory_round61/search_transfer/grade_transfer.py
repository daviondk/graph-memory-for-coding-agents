"""Grade sealed predictions on the held-out tasks; aggregate the paired task clusters."""
import argparse
from collections import Counter
import random

from bind import HERE,digest,read,encode
from common import SEARCH
from score import METHODS,summarize


def contrast(rows, issues, other):
    outcomes={i:[] for i in issues}
    diffs=Counter()
    for r in rows:
        d=int(r["rank"]["immediate"]==1)-int(r["rank"][other]==1)
        outcomes[r["issue"]].append(d)
        diffs[d]+=1
    matrix=[(sum(v),len(v)) for v in outcomes.values()]
    signs=Counter((d>0)-(d<0) for d,n in matrix)
    rng=random.Random(61331)
    boot=[]
    for _ in range(20000):
        sample=rng.choices(matrix,k=len(matrix))
        count=sum(n for d,n in sample)
        if count:
            boot.append(100*sum(d for d,n in sample)/count)
    boot.sort()
    return dict(n=len(rows),win=diffs[1],loss=diffs[-1],tie=diffs[0],issues_up=signs[1],
                issues_down=signs[-1],issues_tied=signs[0],diff_pp=(100*(diffs[1]-diffs[-1])/len(rows) if rows else None),
                ci95_pp=([boot[int(len(boot)*.025)-1],boot[int(len(boot)*.975)-1]] if boot else None))


def list_effect(rows):
    return dict(n=len(rows),available=sum(r["pos"]>0 for r in rows),hit1=sum(r["pos"]==1 for r in rows),
                hit3=sum(0<r["pos"]<=3 for r in rows),slots=sum(r["k"] for r in rows),
                uniform_expected_hits=sum(1/r["k"] for r in rows if r["pos"]>0))


def score_transfer():
    seal=read(HERE/"forecast-seal.json")
    assert seal["events"]==digest(HERE/"events.json.gz") and seal["predictions"]==digest(HERE/"predictions.json.gz")
    locked=read(HERE/"cohort.json")["tasks"]
    issues=sorted(locked)
    traces=read(HERE/"events.json.gz")
    forecasts=read(HERE/"predictions.json.gz")
    scored,immediate,cold=[],[],[]
    for t,forecast in zip(traces,forecasts,strict=True):
        visited=set()
        for i,(ev,pred) in enumerate(zip(t["events"],forecast,strict=True)):
            if ev[0] not in ("open","window"):
                continue
            target=ev[1]
            before=pred["previous"]
            if ev[0]=="open" and target!=before:
                if pred["last"] in SEARCH:
                    lst=pred["search_only"]
                    effect=dict(issue=t["issue"],actor=t["actor"],step=i,k=len(lst),pos=lst.index(target)+1 if target in lst else 0)
                    if before is not None:
                        immediate.append(effect)
                    elif lst:
                        cold.append(effect)
                if before is not None:
                    rank,size={},{}
                    for m in (*METHODS,"ceiling"):
                        order=pred[m]
                        assert len(order)==len(set(order)) and before not in order
                        rank[m]=order.index(target)+1 if target in order else 0
                        size[m]=len(order)
                    scored.append(dict(issue=t["issue"],repo=t["repo"],actor=t["actor"],at=i,previous=pred["last"],
                                       new=target not in visited,rank=rank,size=size))
            visited.add(target)
    panels=dict(all=scored,first_open=[r for r in scored if r["new"]],revisit=[r for r in scored if not r["new"]],
                after_search=[r for r in scored if r["previous"] in SEARCH],other_prefix=[r for r in scored if r["previous"] not in SEARCH])
    for key in ("repo","actor"):
        for val in sorted({s[key] for s in traces}):
            panels[val]=[r for r in scored if r[key]==val]
    result=dict(tasks=len(issues),traces=len(traces),unavailable=sum("unavailable" in s for s in read(HERE/"projection.json")["sources"]),
                steps=sum(len(t["events"]) for t in traces),panels={k:summarize(v) for k,v in panels.items()},
                comparisons={m:contrast(scored,issues,m) for m in ("mru","reverse","search_first","linear","history")},
                type_counts=dict(Counter(ev[0] for t in traces for ev in t["events"])),
                lists={k:{g:list_effect(v) for g,v in {"all":a,"empty":[r for r in a if not r["k"]],
                        "single":[r for r in a if r["k"]==1],"multiple":[r for r in a if r["k"]>1]}.items()}
                       for k,a in (("after_search_switch",immediate),("cold_immediate_open",cold))})
    return {"results.json":result,"scored.json.gz":dict(switches=scored,cold=cold,post_search=immediate)}


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify",action="store_true")
    args=ap.parse_args()
    outputs=score_transfer()
    for n,o in outputs.items():
        if args.verify:
            assert read(HERE/n)==o
        else:
            (HERE/n).write_bytes(encode(n,o))
    print(outputs["results.json"]["panels"]["all"])
    print(outputs["results.json"]["comparisons"]["mru"],outputs["results.json"]["lists"])
