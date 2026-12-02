"""Independent Fraction/rational counterfactuals and per-task cross-run reconciliation."""
from collections import Counter
from fractions import Fraction
import gzip
import json
from pathlib import Path
import sys

from extract import save

HERE=Path(__file__).resolve().parent


def load(name):
    p=HERE/name
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())


def ranks(window,deleted):
    score={}
    priority={}
    for j,(_,d,paths) in enumerate(window):
        if j in deleted:
            continue
        assert d==len(set(paths))==len(paths)
        weight=Fraction(1,d)
        for i,p in enumerate(paths):
            score[p]=score.get(p,0)+weight
            priority[p]=(-j,i)
    return {p:i+1 for i,p in enumerate(sorted(score,key=lambda p:(-score[p],priority[p])))}


def inspect(window,row):
    last=len(window)-1
    full=ranks(window,set())
    front=list(full)[:3]
    assert front==row["front"]
    one=front.copy()
    all_safe=front.copy()
    maxrank={p:full[p] for p in front}
    distance={}
    changes=Counter()
    worlds=range(1<<last) if len(window)<=8 else [0]+[1<<i for i in range(last)]
    for mask in worlds:
        deleted={j for j in range(last) if mask>>j&1}
        now=ranks(window,deleted)
        places=list(now)[:3]
        if len(deleted)==1:
            changes["order"]+=places!=front
            changes["set"]+=set(places)!=set(front)
            one=[p for p in one if p in places]
        for p in front:
            if p not in places:
                distance[p]=min(distance.get(p,last+1),len(deleted))
            if maxrank[p] is not None:
                maxrank[p]=max(maxrank[p],now[p]) if p in now else None
        all_safe=[p for p in all_safe if p in places]
    if len(window)>8:
        for p in front:
            best_for_competitors={j for j,(_,_,paths) in enumerate(window[:-1]) if p in paths}
            maxrank[p]=ranks(window,best_for_competitors).get(p)
        all_safe=[p for p in front if maxrank[p] is not None and maxrank[p]<=3]
    assert one==row["safe1"] and all_safe==row["safeall"]
    assert {str(p):r for p,r in maxrank.items()}==row["any_worst"]
    assert changes["order"]==row["one_order_changes"] and changes["set"]==row["one_set_changes"]
    return len(worlds),Counter(distance[p] for p in one if p not in all_safe) if len(window)<=8 else Counter()


def main(verify):
    bank,roster,panels,stats=[load(n) for n in ("events.json.gz","roster.json.gz","rows.json.gz","results.json")]
    results={}
    cases=[]
    all_tasks=[]
    for run,rows in panels.items():
        counts=Counter()
        histogram=Counter()
        tasks,projects=set(),set()
        for sid,expected in rows.items():
            seq=bank[sid]
            assert len(expected)==len(seq)
            for right,row in enumerate(expected):
                window=seq[max(0,right-15):right+1]
                worlds,distance=inspect(window,row)
                counts["windows"]+=1
                counts["exhaustive_windows"]+=len(window)<=8
                counts["rankings"]+=worlds
                histogram.update(distance)
                if row["safeall"]!=row["safe1"]:
                    tasks.add(roster[sid]["task"])
                    projects.add(roster[sid]["project"])
        h=stats[run]["H16"]["counts"]
        assert (len(tasks),len(projects))==(h["loss_tasks"],h["loss_projects"])
        results[run]=dict(counts,minimum_withdrawals_for_gap=dict(histogram))
        cases.append((tasks,projects))
        all_tasks.append({roster[s]["task"] for s in rows})
    results["common_included_tasks"]=len(set.intersection(*all_tasks))
    for i,axis in enumerate(("tasks","projects")):
        results["affected_"+axis+"_intersection"]=len(cases[0][i]&cases[1][i])
        results["affected_"+axis+"_union"]=len(cases[0][i]|cases[1][i])
    save("audit.json",results,verify)
    print(results)


if __name__=="__main__":
    main("--verify" in sys.argv)
