"""Independent enumeration of decision trees, legal completions and posterior risk."""
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from itertools import combinations, product
from math import prod
import json
import random
import sys
import evaluation
import study

def check(truth,num,den,a):
    g=len(num); worlds=range(2**g)
    dist={w:prod(num[j] if (w>>j)&1 else den-num[j] for j in range(g)) for w in worlds}
    assert sum(dist.values())==a["total"]==den**g
    label={w:(truth>>w)&1 for w in worlds}
    @lru_cache(None)
    def mix(known,value):
        compatible=[w for w in worlds if w&known==value]
        assert compatible
        mass=[sum(dist[w] for w in compatible if label[w]==b) for b in (0,1)]
        return min(mass),sum(mass) if len({label[w] for w in compatible})==1 else 0,tuple(mass)
    def read_bit(m,v,j):
        b=1<<j
        z=mix(m|b,v)
        h=mix(m|b,v|b)
        return z[0]+h[0],z[1]+h[1]
    truth0=label[2**g-1]
    assert sum(dist[w]*label[w] for w in worlds)==a["yes"]
    anchors=[]
    for bound in (95,100):
        valid=[]
        for m in worlds:
            legal=[w for w in worlds if w&m==m]
            if bound==100:
                accept=all(label[w]==truth0 for w in legal)
            else:
                mass=sum(dist[w] for w in legal)
                accept=mass>0 and sum(dist[w] for w in legal if label[w]==truth0)*100>=95*mass
            if accept:valid.append(m)
        anchors.append(min(valid,key=lambda m:(m.bit_count(),m)) if valid else None)
    assert a["pins"]==anchors
    assert tuple(a["none"])==mix(0,0)[:2]
    choices=[(read_bit(0,0,j)[0],j,read_bit(0,0,j)[1]) for j in range(g)]
    if not choices:
        assert not a["plans"] and a["budget"]==0
        return 0
    assert tuple(a["one"])==min(choices)
    if g==1:
        assert not a["plans"] and a["budget"]==1
        return 0
    assert a["budget"]==2
    plans=[]
    for first in range(g):
        candidates=[k for k in range(g) if k!=first]
        left={j:read_bit(1<<first,0,j) for j in candidates}
        right={j:read_bit(1<<first,1<<first,j) for j in candidates}
        for j,k in product(candidates,repeat=2):
            plans.append((left[j][0]+right[k][0],first,j,k,left[j][1]+right[k][1]))
    def encode(p):
        return [p[0],p[4],*p[1:4]]
    fixed=[p for p in plans if p[1]<p[2] and p[2]==p[3]]
    assert a["plans"]["adaptive"]==encode(min(plans))
    assert a["plans"]["fixed"]==encode(min(fixed))
    assert a["plans"]["greedy"]==encode(min(p for p in plans if p[1]==min(choices)[1]))
    assert a["plans"]["recent"]==encode(next(p for p in plans if p[1:4]==(g-1,g-2,g-2)))
    return len(plans)

def run():
    source={r["key"]:r for r in study.data()}
    answers=study.load("answers.json.gz")
    n_trees=0
    for row in answers:
        original=source[row["key"]];g=row["g"]
        if row["scenario"]=="uniform":num,d=[1]*g,2
        else:
            d=4*g
            num=[g+1+2*i for i in range(g)]
            if row["scenario"]=="reverse":num.reverse()
        n_trees+=check(int(original["truth"],16),num,d,row["answer"])
    rng=random.Random(75036)
    fixtures=[(0,[],1),(1,[],1),(2,[0],1),(2,[1],1),(10,[0,1],1),(6,[1,1],2)]
    # Query the selector first in a multiplexer to make a budget of two sufficient.
    mux=sum(1<<w for w in range(8) if ((w>>(2 if w&1 else 1))&1))
    fixtures.append((mux,[1]*3,2))
    fixtures.append((((1<<64)-1)^1,[1]*6,2))
    for g in range(2,7):
        for _ in range(16):
            fixtures.append((rng.getrandbits(1<<g),[rng.randrange(5) for j in range(g)],4))
    n_synthetic=0
    for truth,num,d in fixtures:
        table=evaluation.sparse(truth,num,d)
        assert table==evaluation.zeta(truth,num,d)
        a=evaluation.solve(truth,num,d,table)
        n_synthetic+=check(truth,num,d,a)
    mux_ans=evaluation.solve(mux,[1,1,1],2,evaluation.zeta(mux,[1,1,1],2))
    assert mux_ans["plans"]["adaptive"][0]==0<mux_ans["plans"]["fixed"][0]
    deg=evaluation.solve(2,[0],1,evaluation.zeta(2,[0],1))
    assert deg["pins"]==[None,1] and deg["none"]==(0,0)
    return dict(queries=len(source),scenario_queries=len(answers),directly_enumerated_trees=n_trees,
                synthetic_queries=len(fixtures),synthetic_trees=n_synthetic,seed=75036,
                source_sha256=study.EXPECTED)

if __name__=="__main__":
    obj=run()
    study.store("audit.json",obj,"--verify" in sys.argv)
    print(obj)
