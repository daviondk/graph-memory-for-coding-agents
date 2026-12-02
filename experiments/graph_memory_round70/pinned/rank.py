"""Possible top-k under mandatory events, positive event-uniform weights and chronological ties."""
from collections import defaultdict
from functools import lru_cache
from math import lcm


def weights(events):
    unit=lcm(*(d for d,_ in events))
    return [unit//d for d,_ in events]


def ranking(events,mask,k):
    total={}
    ws=weights(events)
    for j in reversed(range(len(events))):
        if mask>>j & 1:
            for p in events[j][1]:
                total[p]=total.get(p,0)+ws[j]
    return tuple(sorted(total,key=total.get,reverse=True)[:k])


def allowed_masks(n,mandatory):
    free=((1<<n)-1)^mandatory
    mask=free
    while True:
        yield mask|mandatory
        if not mask:
            break
        mask=(mask-1)&free


def enumeration(events,mandatory,k):
    return {p for mask in allowed_masks(len(events),mandatory) for p in ranking(events,mask,k)}


def base(events,mandatory,ws):
    scores=defaultdict(int)
    last={}
    for j,(_,paths) in enumerate(events):
        if mandatory>>j & 1:
            for i,p in enumerate(paths):
                scores[p]+=ws[j]
                last[p]=(j,-i)
    return dict(scores),last


def canonical(events,mandatory,k):
    if not k:
        return set()
    _,last=base(events,mandatory,weights(events))
    support=defaultdict(int)
    reached=set()
    for j,(_,paths) in enumerate(events):
        for p in paths:
            support[p]|=1<<j
            if p not in reached and j>=last.get(p,(-1,0))[0]:
                if p in ranking(events,mandatory|support[p],k):
                    reached.add(p)
    return reached


def incremental(events,mandatory,k):
    """One running score map per candidate, stopping after its first witness."""
    if not k:
        return set()
    ws=weights(events)
    fixed,last=base(events,mandatory,ws)
    mentions=defaultdict(list)
    for j,(_,paths) in enumerate(events):
        for p in paths:
            mentions[p].append(j)
    reached=set()
    for p,indices in mentions.items():
        scores=dict(fixed)
        order=dict(last)
        minimum=last.get(p,(-1,0))[0]
        for j in indices:
            if not mandatory>>j & 1:
                for i,q in enumerate(events[j][1]):
                    scores[q]=scores.get(q,0)+ws[j]
                    order[q]=max(order.get(q,(-1,0)),(j,-i))
            if j<minimum:
                continue
            cutoff=(scores[p],order[p])
            ahead=0
            for q,v in scores.items():
                if (v,order[q])>cutoff:
                    ahead+=1
                    if ahead==k:
                        break
            if ahead<k:
                reached.add(p)
                break
    return reached


def margins(events,mandatory,k):
    """Only mandatory-score rivals and same-event predecessors can beat the candidate."""
    if not k:
        return set()
    ws=weights(events)
    fixed,last=base(events,mandatory,ws)
    optional=defaultdict(int)
    masks=defaultdict(int)
    for j,(_,paths) in enumerate(events):
        for p in paths:
            masks[p]|=1<<j
    # Mass of a bit set is shared across all queries in this window; all weights are exact.
    @lru_cache(maxsize=4096)
    def mass(bits):
        s=0
        while bits:
            bit=bits&-bits
            s+=ws[bit.bit_length()-1]
            bits^=bit
        return s
    reached=set()
    for j,(_,paths) in enumerate(events):
        preceding=set()
        flag=1<<j
        for p in paths:
            if not flag & mandatory:
                optional[p]|=flag
            if p not in reached and j>=last.get(p,(-1,0))[0]:
                score=fixed.get(p,0)
                rivals={q for q,v in fixed.items() if v>score or (v==score and last[q][0]>j)}
                rivals.update(q for q in preceding if fixed.get(q,0)>=score)
                ahead=0
                bits=optional[p]
                for q in rivals:
                    gap=score-fixed.get(q,0)+mass(bits&~masks[q])
                    if gap<0 or (gap==0 and (last.get(q,(-1,0))[0]>j or q in preceding)):
                        ahead+=1
                        if ahead==k:
                            break
                if ahead<k:
                    reached.add(p)
            preceding.add(p)
    return reached
