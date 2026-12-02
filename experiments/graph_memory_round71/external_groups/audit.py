"""Replay callback grouping directly from type skeleton and rank every realizable active mask."""
from collections import Counter
from itertools import product
from math import lcm
import sys
from project import HERE,load,store


def units(skeleton):
    tick={}
    current=None
    emitted=[]
    for each in skeleton:
        time,kind=each[:2]
        if kind=="c":
            if current is None:
                current=time
            tick[time]=current
        else:
            current=None
            if len(each)==3:
                emitted.append(tick[each[2]])
    return emitted


def summary(window,keep):
    w=lcm(*(d for _,d,_ in window))
    scores=Counter()
    latest={}
    for j,event in enumerate(window):
        if j in keep:
            _,d,paths=event
            for i,p in enumerate(paths):
                scores[p]+=w//d
                latest[p]=(-j,i)
    return sorted(scores,key=lambda p:(-scores[p],latest[p]))


def approach(window,groups,required):
    optional=[g for g in groups if g!=required]
    worlds=[]
    for active in product((False,True),repeat=len(optional)):
        keep=required.union(*(g for g,flag in zip(optional,active) if flag))
        worlds.append(summary(window,keep))
    population=set.union(*(set(v) for v in worlds))
    return len(worlds),{p:(min(r),max(r),len(r)<len(worlds)) for p in population
        for r in [[v.index(p)+1 for v in worlds if p in v]]}


def audit(verify):
    counts=Counter()
    group=load(HERE/"ids.json.gz")
    raw=load(HERE.parent/"external/events.json.gz")
    scored=load(HERE/"windows.json.gz")
    for key,panel in scored.items():
        kind=key.split("/")[1]
        if kind=="native":
            assert not panel and not any(g["fields"] for g in group.values())
            continue
        for sid,refs in panel.items():
            obs=units(group[sid]["skeleton"])
            seq=raw[sid]
            assert len(refs)==len(seq)==len(obs)
            for right,row in enumerate(refs):
                start=max(0,right+1-16)
                labels=obs[start:right+1]
                w=seq[start:right+1]
                sets=[{j for j,v in enumerate(labels) if v==l} for l in dict.fromkeys(labels)]
                locked={j for j,v in enumerate(labels) if v==labels[-1]}
                assert [sum(1<<j for j in g) for g in sets]==row["blocks"]
                assert locked==sets[row["required"].bit_length()-1]
                ng,joint=approach(w,sets,locked)
                ni,free=approach(w,[locked]+[{j} for j in range(len(w)) if j not in locked],locked)
                costs=Counter(group_worlds=ng,independent_worlds=ni)
                for p,(best,worst,missing) in joint.items():
                    lo,hi,absent=free[p]
                    assert absent==missing
                    costs.update(dict(best_changed=lo!=best,worst_changed=hi!=worst,
                                      lost_possible=lo<=3<best,new_guarantees=not absent and worst<=3<hi))
                for k,v in costs.items():
                    assert v==row["counts"].get(k,0)
                counts["windows"]+=1
                counts["group_masks"]+=ng
                counts["independent_masks"]+=ni
    store("audit.json",dict(counts),verify)
    print(counts)


if __name__=="__main__":
    audit("--verify" in sys.argv)
