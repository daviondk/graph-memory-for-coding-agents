"""Fixed-width insertion inside a shared ranking. Offsets refer to its original one-based ranks."""
from collections import Counter
from fractions import Fraction


def search_order(events):
    count=Counter()
    for paths in reversed(events):
        if not paths:
            continue
        weight=Fraction(1,len(paths))
        for p in paths:
            count[p]+=weight
    return sorted(count,key=count.__getitem__,reverse=True)


def unique(items):
    return list(dict.fromkeys(items))


def features(q):
    seen=q["seen"]
    prior=set(seen)
    base=seen+[x for x in q["path"] if x not in prior]
    positions={p:i for i,p in enumerate(base,1)}
    protected=min(len(base),max(1,len(seen)))
    imports=sorted({positions[p] for p in q["edges"] if positions.get(p,0)>protected})[:2]
    fake=[positions[p] for p in q["placebo"] if positions.get(p,0)>protected][:2]
    return positions, protected, imports, fake


def forecast(state, search_candidates):
    pos,k,imports,fake=state
    found=unique([pos[p] for p in search_candidates if pos.get(p,0)>k])[:2]
    return dict(pool=len(pos),keep=k,imports=imports,search=found,fake=fake)


def variants(row):
    a,b,p=row["imports"],row["search"],row["fake"]
    return dict(base=[],imports=a,search=b,combined=unique(b+a)[:2],
                import_first=unique(a+b)[:2],placebo=unique(b+p)[:2])


def after(original,keep,insert):
    if not original or original<=keep:
        return original
    if original in insert:
        return keep+1+insert.index(original)
    return original+sum(pos>original for pos in insert)
