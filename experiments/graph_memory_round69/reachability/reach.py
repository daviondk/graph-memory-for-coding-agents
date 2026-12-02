"""Exact possible top-k files under arbitrary source deletion and positive source-uniform votes."""
from collections import defaultdict
from math import lcm


def rank(events,mask,k):
    total={}
    unit=lcm(*(den for den,_ in events))
    for j in reversed(range(len(events))):
        if mask & (1<<j):
            den,paths=events[j]
            contribution=unit//den
            for p in paths:
                total[p]=total.get(p,0)+contribution
    return tuple(sorted(total,key=total.get,reverse=True)[:k])


def enumeration(events,k):
    return set().union(*(rank(events,m,k) for m in range(1<<len(events))))


def supported_masks(events):
    support=defaultdict(int)
    for j,(_,paths) in enumerate(events):
        for p in paths:
            support[p]|=1<<j
            yield p,support[p]


def canonical(events,k):
    """Slow exact comparator: evaluate each canonical subset using the original ranking function."""
    winners=set()
    if k:
        for p,mask in supported_masks(events):
            if p not in winners and p in rank(events,mask,k):
                winners.add(p)
    return winners


class PrefixIntersection:
    """Append-only exact winner set. A fresh window can be built with repeated add calls."""
    def __init__(self,k):
        self.k=k
        self.winners=set()
        self.common={}
    def add(self,paths):
        if not self.k:
            return
        current=set(paths)
        preceding=set()
        for p in paths:
            if p not in self.winners:
                shared=self.common.get(p)
                if shared is None:
                    shared=current.copy()
                else:
                    shared.intersection_update(current)
                if len(preceding & shared)<self.k:
                    self.winners.add(p)
                    self.common.pop(p,None)
                else:
                    self.common[p]=shared
            preceding.add(p)


def closure(events,k):
    state=PrefixIntersection(k)
    for _,ps in events:
        state.add(ps)
    return state.winners


def postings(events,k):
    """Bit-postings alternative. q ties p iff q's prefix contains p's entire support."""
    masks=defaultdict(int)
    found=set()
    for j,(_,ps) in enumerate(events):
        flag=1<<j
        for p in ps:
            masks[p]|=flag
        for position,p in enumerate(ps):
            if p not in found:
                s=masks[p]
                rivals=sum(1 for q in ps[:position] if masks[q]&s==s)
                if rivals<k:
                    found.add(p)
    return found


def latest(events,k):
    support=dict(supported_masks(events))
    return {p for p,mask in support.items() if p in rank(events,mask,k)}


def heads(events,k):
    return {p for _,ps in events for p in ps[:k]}


def project(events,keep):
    return tuple((d,tuple(p for p in ps if p in keep)) for d,ps in events)
