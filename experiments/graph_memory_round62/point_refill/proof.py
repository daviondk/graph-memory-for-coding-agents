"""Independent finite-state oracle for exact batched refinement over two consecutive edits/reads."""
from collections import Counter
import itertools
import json
from pathlib import Path
import sys

N=4
K=2
IDS=range(N)
MASKS=list(itertools.product((0,1),repeat=N))
ORDERS=list(itertools.permutations(IDS))


def ordered(values, order):
    return sorted(IDS,key=lambda i:(-values[i],order[i]))[:K]


def initial(truth):
    top=sorted((v for v in truth if v),reverse=True)
    threshold=top[K-1] if len(top)>=K else 1
    scores={i:v for i,v in enumerate(truth) if v>=threshold}
    return scores,threshold-1,{}


def change(state, increments):
    scores,base,extra=state
    scores,extra=scores.copy(),extra.copy()
    for i,add in enumerate(increments):
        if not add:
            continue
        if i in scores or not base:
            scores[i]=scores.get(i,0)+add
        else:
            extra[i]=extra.get(i,0)+add
    return scores,base,extra


def resolve(state,truth,order):
    scores,b,extra=state
    key=lambda i,x:(x,-order[i])
    claimed=[scores.get(i,0) for i in IDS]
    kth=ordered(claimed,order)[-1]
    assert all(claimed[i]==truth[i] for i in scores)
    assert all(truth[i]<=b+extra.get(i,0) for i in IDS if i not in scores)
    rivals=[i for i in extra if key(i,b+extra[i])>key(kth,claimed[kth])]
    for i in rivals:
        claimed[i]=truth[i]
    got=ordered(claimed,order)
    expected=ordered(truth,order)
    assert [(i,claimed[i]) for i in got]==[(i,truth[i]) for i in expected]
    promoted=(scores|{i:truth[i] for i in rivals},b,{i:n for i,n in extra.items() if i not in rivals})
    return promoted,len(rivals)


def run():
    tally=Counter()
    for prior in itertools.product(range(3),repeat=N):
        state=initial(prior)
        for mask in MASKS:
            now=[a+b for a,b in zip(prior,mask)]
            advanced=change(state,mask)
            first,amount=resolve(advanced,now,tuple(IDS))
            tally["first_queries"]+=1
            tally["first_point_targets"]+=amount
            for update in MASKS:
                then=[a+b for a,b in zip(now,update)]
                next_state=change(first,update)
                for order in ORDERS:
                    _,count=resolve(next_state,then,order)
                    tally["second_queries"]+=1
                    tally["second_with_point_targets"]+=bool(count)
                    if count>1:
                        tally["multiple"]+=1
    # In a signed graph, a decrease of the leading file can expose an untouched omitted node.
    old=(3,2,1,0)
    scores,b,extra=initial(old)
    scores[0]=0
    assert b==1 and not extra
    after=(0,2,1,0)
    claimed=[scores.get(i,0) for i in IDS]
    assert ordered(claimed,tuple(IDS))!=ordered(after,tuple(IDS))
    # Missing an insertion can leave a hidden competitor above the stored upper bound.
    hidden=(3,2,4,0)
    assert ordered(old,tuple(IDS))!=ordered(hidden,tuple(IDS))
    return dict(counts=dict(tally),unreported_insert=dict(before=old,after=hidden),
                decrease=dict(before=old,after=after))


if __name__=="__main__":
    result=json.loads(json.dumps(run()))
    path=Path(__file__).with_name("finite-checks.json")
    if "--verify" in sys.argv:
        assert json.loads(path.read_bytes())==result
    else:
        path.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(result["counts"])
