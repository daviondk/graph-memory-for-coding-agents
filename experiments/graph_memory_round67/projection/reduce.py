"""Minimum sublists sufficient to replay a specified family of graph-memory queries."""
from functools import lru_cache
from itertools import combinations


def signed_top(pool, keep, search, imports, depth):
    limit=min(pool,depth)
    head=tuple(range(1,min(keep,limit)+1))
    slots=min(2,limit-len(head))
    moves=tuple(dict.fromkeys((*search,*imports)))[:slots]
    missing=limit-len(head)-len(moves)
    rest=[]
    i=keep+1
    while len(rest)<missing:
        if i not in moves:
            rest.append(i)
        i+=1
    return head+moves+tuple(rest)


def answers(n,h,s,a,depths,masks):
    return tuple(signed_top(n,h,s if mask&1 else (),a if mask&2 else (),k)
                 for k in depths for mask in masks)


def subs(values):
    return [p for length in range(len(values)+1) for p in combinations(values,length)]


@lru_cache(maxsize=16384)
def valid(n,h,s,a,depths,masks):
    goal=answers(n,h,s,a,depths,masks)
    choices=[(x,y) for x in subs(s) for y in subs(a) if answers(n,h,x,y,depths,masks)==goal]
    return sorted(choices,key=lambda p:(len(p[0])+len(p[1]),p))


def options(row,depths,masks):
    source,n,h,s,a=row
    return [(source,n,h,x,y) for x,y in valid(n,h,s,a,depths,masks)]


def online(rows,depths,mode):
    last=None
    for step,*raw in rows:
        record=tuple(raw)
        source,n,h,s,a=raw
        if mode=="full":
            selected=record
        elif mode=="cap":
            slots=min(2,max(0,min(max(depths),n)-h))
            selected=source,n,h,s[:slots],a[:slots]
        else:
            opts=options(record,depths,(3,) if mode=="joint_only" else (0,1,2,3))
            selected=last if mode=="reuse" and last in opts else opts[0]
        yield (step,*selected)
        last=selected


def edge_count(state):
    return len(state[-2])+len(state[-1])


def optimal_sequence(choices):
    """Shortest path over layered admissible states, ordered by writes and entries."""
    scores={None:(0,0)}
    parents=[]
    for opts in choices:
        next_scores={}
        pred={}
        for state in opts:
            costs=[]
            for old,(writes,edges) in scores.items():
                changed=old!=state
                costs.append(((writes+int(changed),edges+(edge_count(state) if changed else 0)),old))
            score,origin=min(costs,key=lambda x:x[0])
            next_scores[state]=score
            pred[state]=origin
        parents.append(pred)
        scores=next_scores
    if not parents:
        return [],(0,0)
    state=min(scores,key=scores.get)
    cost=scores[state]
    out=[]
    for layer in reversed(parents):
        out.append(state)
        state=layer[state]
    return out[::-1],cost


def offline(rows,depths):
    choices=[options(row[1:],depths,(0,1,2,3)) for row in rows]
    selected,cost=optimal_sequence(choices)
    return [(row[0],*state) for row,state in zip(rows,selected,strict=True)],cost
