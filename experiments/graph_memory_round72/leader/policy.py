"""Incremental leader is exactly one bit in addition to the three fixed-size queues."""
from itertools import chain

def first3(xs):
    distinct=[]
    for p in xs:
        if p not in distinct:
            distinct.append(p)
            if len(distinct)==3:break
    return tuple(distinct)

EMPTY=((),(),(),0,False)

def transition(state,search,action):
    touches,reads,searches,c,action_last=state
    if search:
        searches=first3(chain(search,searches));c=min(3,len(search));action_last=False
    if action:
        kind,p=action;touches=first3(chain([p],touches));action_last=True
        if kind=="read":reads=first3(chain([p],reads))
    return touches,reads,searches,c,action_last

def issue(state,kind):
    t,r,s,c,action_last=state
    leader=next(iter(t if action_last else s),None)
    recent=s[:c];reserve=first3(chain(t,recent,s))
    instruction=(r,recent,recent) if kind=="read" else (t,t,t)
    typed=[]
    for queue in instruction:
        for p in chain(queue,reserve):
            if p not in typed:typed.append(p);break
    promoted=[leader,*(p for p in typed if p!=leader)] if leader in typed else typed.copy()
    return typed,promoted,leader
