"""Three exact decision procedures for one file with fixed support."""
from collections import Counter
from dataclasses import dataclass
from math import lcm
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent/".local"))
import z3


@dataclass
class Query:
    rows:list
    fixed:int
    target:int
    weights:list
    baseline:list
    support:list
    favorable:list
    amount:int
    full:int
    optional:list
    rivals:list


def common(events,fixed,target):
    files=sorted({p for _,rs in events for p in rs})
    ids={p:i for i,p in enumerate(files)}
    rows=[[ids[p] for p in rs] for _,rs in events]
    unit=lcm(*(d for d,_ in events))
    weights=[unit//d for d,_ in events]
    p=ids[target]
    n=len(files)
    last=max((i,-k) for i,rs in enumerate(rows) if fixed>>i&1 for k,v in enumerate(rs) if v==p)
    support=[0]*n
    base=[0]*n
    favorable=[0]*n
    for i,rs in enumerate(rows):
        for j,q in enumerate(rs):
            support[q]|=1<<i
            if (i,-j)>last:
                favorable[q]|=1<<i
            if fixed>>i&1:
                base[q]+=weights[i]
    assert support[p]&~fixed==0
    return Query(rows,fixed,p,weights,base,support,favorable,base[p],(1<<len(events))-1,
                 [i for i in range(len(events)) if not fixed>>i&1],[q for q in range(n) if q!=p])


def beats(query,q,value,mask):
    return value>query.amount or value==query.amount and bool(query.favorable[q]&mask)


def score(query,q,mask):
    free=query.support[q]&mask&~query.fixed
    result=query.baseline[q]
    while free:
        bit=free&-free
        result+=query.weights[bit.bit_length()-1]
        free^=bit
    return result


def ahead(query,mask,cap=2):
    k=0
    for q in query.rivals:
        if beats(query,q,score(query,q,mask),mask):
            k+=1
            if k>=cap:
                break
    return k


def endpoints(query):
    if ahead(query,query.fixed)!=0:
        raise ValueError("the panel must start first")
    count=ahead(query,query.full)
    return (count<2,query.full if count==1 else None)


def gray_build(query):
    return list(query.baseline),[beats(query,q,query.baseline[q],query.fixed) for q in range(len(query.baseline))]


def gray(query,built,stats):
    scores,leading=built
    nlead=sum(leading)
    current=query.fixed
    limit=1<<len(query.optional)
    for k in range(limit):
        if k:
            bit=(k&-k).bit_length()-1
            source=query.optional[bit]
            step=1<<source
            current^=step
            weight=query.weights[source] if current&step else -query.weights[source]
            for q in query.rows[source]:
                scores[q]+=weight
                now=beats(query,q,scores[q],current)
                nlead+=now-leading[q]
                leading[q]=now
        if nlead==1:
            stats["masks"]=k+1
            return current
    stats["masks"]=limit
    return None


def coalition_build(query):
    result=[]
    for q in query.rivals:
        if beats(query,q,score(query,q,query.full),query.full):
            choice=[s for s in query.optional if query.support[q]>>s&1]
            choice.sort(key=lambda i:(-query.weights[i],i))
            suffix=[0]*(len(choice)+1)
            rem_mask=[0]*(len(choice)+1)
            for i in range(len(choice)-1,-1,-1):
                suffix[i]=suffix[i+1]+query.weights[choice[i]]
                rem_mask[i]=rem_mask[i+1]|(1<<choice[i])
            result.append((q,choice,suffix,rem_mask))
    return result


def coalition(query,built,stats):
    checked=set()
    nodes=0
    for q,choices,suffix,rem in built:
        stack=[(0,query.fixed,query.baseline[q])]
        while stack:
            i,mask,amount=stack.pop()
            nodes+=1
            if beats(query,q,amount,mask):
                removable=mask&~query.fixed
                minimal=True
                while removable:
                    b=removable&-removable
                    if beats(query,q,amount-query.weights[b.bit_length()-1],mask^b):
                        minimal=False
                        break
                    removable^=b
                if minimal and mask not in checked:
                    checked.add(mask)
                    if ahead(query,mask)==1:
                        stats.update(nodes=nodes,coalitions=len(checked))
                        return mask
                continue
            if i>=len(choices) or not beats(query,q,amount+suffix[i],mask|rem[i]):
                continue
            j=choices[i]
            stack.append((i+1,mask,amount))
            stack.append((i+1,mask|(1<<j),amount+query.weights[j]))
    stats.update(nodes=nodes,coalitions=len(checked))
    return None


def z3_build(query):
    cap=(1<<31)-1
    fallback=max([query.amount+1,*query.weights,sum(query.weights)])>cap
    solver=z3.Solver() if fallback else z3.SolverFor("QF_FD")
    solver.set(timeout=10000,random_seed=72083)
    x={i:z3.Bool("s"+str(i)) for i in query.optional}
    lead=[]
    def threshold(terms,bound):
        if bound<=0:
            return z3.BoolVal(True)
        if sum(w for _,w in terms)<bound:
            return z3.BoolVal(False)
        if fallback:
            return z3.Sum([z3.If(v,w,0) for v,w in terms])>=bound
        return z3.PbGe(terms,bound)
    for q in query.rivals:
        terms=[(x[i],query.weights[i]) for i in query.optional if query.support[q]>>i&1]
        tie=[x[i] for i in query.optional if query.favorable[q]>>i&1]
        bound=query.amount-query.baseline[q]
        if query.favorable[q]&query.fixed:
            lead.append(threshold(terms,bound))
        elif tie:
            lead.append(z3.Or(threshold(terms,bound+1),z3.And(threshold(terms,bound),z3.Or(*tie))))
        else:
            lead.append(threshold(terms,bound+1))
    solver.add(z3.PbEq([(f,1) for f in lead],1) if lead else z3.BoolVal(False))
    return solver,x,fallback


def z3_decide(query,built,stats):
    solver,x,fallback=built
    stats["int_fallback"]=fallback
    status=solver.check()
    if status==z3.unknown:
        stats["unknown"]=solver.reason_unknown()
        return None
    if status==z3.unsat:
        return None
    model=solver.model()
    return query.fixed|sum(1<<i for i,v in x.items() if z3.is_true(model.eval(v,model_completion=True)))


METHODS={"gray":(gray_build,gray),"coalition":(coalition_build,coalition),"z3":(z3_build,z3_decide)}
