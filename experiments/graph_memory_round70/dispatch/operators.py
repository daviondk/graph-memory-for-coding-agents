"""Clipped conditional ranks, distinct from the set of all attainable ranking slots."""
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
PROJECTED=HERE.parent/"projected"
sys.path.insert(0,str(PROJECTED))
from base import K,extensions,inventory,ordering

BELOW=K+1


def exhaustive(events,m,complete):
    n=len(events)
    worlds=1<<(n-m.bit_count())
    # Keep counters only for files actually present in some returned top-k.
    hits={}
    for mask in extensions(n,m):
        for rank,p in enumerate(ordering(events,mask),1):
            if p in hits:
                item=hits[p]
                item[0]+=1
                item[1]=min(item[1],rank)
                item[2]=max(item[2],rank)
            else:
                hits[p]=[1,rank,rank]
    answer=[]
    for p,support in sorted(complete.items()):
        absence=not bool(support&m)
        present=worlds-(1<<(n-(support|m).bit_count())) if absence else worlds
        assert present>0
        count,best,worst=hits.get(p,(0,BELOW,BELOW))
        answer.append((p,best,BELOW if count<present else worst,absence))
    return tuple(answer),worlds


def canonical(events,m,complete,retained):
    n=len(events)
    full=(1<<n)-1
    cache={}
    def at(mask,p):
        if mask not in cache:
            cache[mask]={q:i for i,q in enumerate(ordering(events,mask),1)}
        return cache[mask].get(p,BELOW)
    answer=[]
    for p,support in sorted(complete.items()):
        fixed=support&m
        can_be_missing=not bool(fixed)
        if p not in retained:
            answer.append((p,BELOW,BELOW,can_be_missing))
            continue
        # The last active mention cannot precede a later fixed mention of this file.
        eligible=support&~((1<<max(0,fixed.bit_length()-1))-1)
        adverse=m|(full^support)
        best,worst=BELOW,1
        while eligible:
            bit=eligible&-eligible
            lo=m|(support&((bit<<1)-1))
            hi=adverse|bit
            best=min(best,at(lo,p))
            worst=max(worst,at(hi,p))
            eligible-=bit
        answer.append((p,best,worst,can_be_missing))
    return tuple(answer),len(cache)


def solve(full,events,m,mode):
    complete=inventory(full)
    n=len(full)
    assert 0<=m<(1<<n) and len(events)==n
    free=n-m.bit_count()
    if mode=="exhaustive" or (mode=="dispatch" and free<=3):
        return exhaustive(events,m,complete)
    if mode in ("canonical","dispatch"):
        retained=complete if full is events else inventory(events)
        return canonical(events,m,complete,retained)
    raise ValueError(mode)


def regressions():
    # An address is present in two admissible worlds, one outside top-3. It also can be absent.
    # Counting top appearances against number of worlds alone would misclassify other files below.
    es=[(0,4,list(enumerate((1,2,3,4)))),(1,1,[(0,4)])]
    expected={0:{1:(1,2,True),2:(2,3,True),3:(3,4,True),4:(1,4,True)},
              2:{1:(2,2,True),2:(3,3,True),3:(4,4,True),4:(1,1,False)},
              3:{1:(2,2,False),2:(3,3,False),3:(4,4,False),4:(1,1,False)}}
    for pins,values in expected.items():
        result=tuple((p,*v) for p,v in sorted(values.items()))
        assert all(solve(es,es,pins,mode)[0]==result for mode in ("canonical","exhaustive","dispatch"))
    assert solve([],[],0,"exhaustive")[0]==solve([],[],0,"canonical")[0]==()
