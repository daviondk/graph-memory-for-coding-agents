"""Minimum evidence cost for a pairwise overtake. Each item is a disjoint source group."""
from fractions import Fraction
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from operators import layout


def problems(case):
    events,_,groups=case
    owner,den=layout(*case)
    widths=[0]*len(groups)
    total_bits=sum(len(paths) for _,paths in events)
    by_path={}
    scores={}
    offset=0
    for i,(width,paths) in enumerate(events):
        group=owner[i]
        offset+=len(paths)
        if group>=0:
            widths[group]+=len(paths)
        unit=(den//width)<<total_bits
        for pos,p in enumerate(paths):
            value=unit+(1<<(offset-pos-1))
            source=by_path.setdefault(p,{})
            source[group]=source.get(group,0)+value
            scores[p]=scores.get(p,0)+value
    leader=max(scores,key=scores.get)
    inputs={}
    for p,rival in by_path.items():
        if p==leader:
            continue
        need=scores[leader]-scores[p]+1
        items=[(x-rival.get(j,0),widths[j],j) for j,x in by_path[leader].items()
               if j>=0 and x>rival.get(j,0)]
        inputs[p]=need,items
    return leader,widths,inputs


def mask_cost(mask,widths):
    return sum(c for j,c in enumerate(widths) if mask & (1<<j))


def ratio_order(items):
    return sorted(items,key=lambda row:(Fraction(row[0],row[1]),row[0],-row[2]),reverse=True)


def initial(need,ordered):
    chosen=[]
    gain=0
    for item in ordered:
        chosen.append(item)
        gain+=item[0]
        if gain>=need:
            break
    if gain<need:
        return None
    mask=0
    cost=0
    for value,price,j in sorted(chosen,key=lambda row:(-row[1],row[0],row[2])):
        if gain-value >=need:
            gain-=value
        else:
            mask |= 1<<j
            cost+=price
    return cost,mask


def solve(need,items,method):
    if sum(v for v,_,_ in items)<need:
        return None
    ordered=ratio_order(items)
    best,mask=initial(need,ordered)
    if method=="Greedy":
        return mask
    if method=="Budget":
        # At exact cost c, a smaller gain can never lead to a cheaper answer.
        gain=[-1]*best
        state=[0]*best
        gain[0]=0
        for v,c,j in ordered:
            for dest in range(best-1,c-1,-1):
                prev=dest-c
                if gain[prev]<0:
                    continue
                new=gain[prev]+v
                if new>=need:
                    best,mask=dest,state[prev] | (1<<j)
                elif new>gain[dest]:
                    gain[dest],state[dest]=new,state[prev] | (1<<j)
        return mask
    assert method=="Bound"

    def can_reach(i,budget,left):
        # Greedy fractional packing bounds every integral packing with this budget.
        for value,price,_ in ordered[i:]:
            if price>budget:
                return value*budget >= left*price
            budget-=price
            left-=value
            if left<=0:
                return True
        return False

    def visit(i,spent,left,selected):
        nonlocal best,mask
        if left<=0:
            if spent<best:
                best,mask=spent,selected
            return
        if i==len(ordered) or spent>=best or not can_reach(i,best-spent-1,left):
            return
        v,c,j=ordered[i]
        if spent+c<best:
            visit(i+1,spent+c,left-v,selected|(1<<j))
        visit(i+1,spent,left,selected)

    visit(0,0,need,0)
    return mask


def optimal_fixed_count(need,items,count,cap):
    # This separate diagnostic does not use either priced solver's result.
    states=[{} for _ in range(count+1)]
    states[0][0]=0
    for ix,(gain,cost,_) in enumerate(items):
        for size in range(min(count,ix+1),0,-1):
            dest=states[size]
            for amount,v in states[size-1].items():
                new=amount+cost
                if new<=cap and v+gain>dest.get(new,-1):
                    dest[new]=v+gain
    return min(price for price,value in states[count].items() if value>=need)


def run(case,method):
    leader,_,tasks=problems(case)
    return leader,{p:solve(need,items,method) for p,(need,items) in tasks.items()}
