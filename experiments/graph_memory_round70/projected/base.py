"""Separate exact oracle and replay utilities for source interventions."""
import gzip
import json
import random
import sys
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
OLD = EXP / "graph_memory_round69/reachability"
sys.path.insert(0,str(OLD))
from reach import closure, project

K = 3
UNIT = 232792560
DATASETS = {"swe":OLD/"swe.json.gz", "swe-agent":EXP/"graph_memory_round69/transfer/swe-agent.json.gz"}


def read(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)


def save(path,data):
    if path.suffix==".gz":
        b=json.dumps(data,sort_keys=True,separators=(",",":")).encode()
        path.write_bytes(gzip.compress(b,mtime=0))
    else:
        path.write_bytes((json.dumps(data,sort_keys=True,indent=2)+"\n").encode())


def hashfile(path):
    return sha256(path.read_bytes()).hexdigest()


def windows(bank):
    result = []
    for sid,seq in sorted(bank.items()):
        for stop in range(1,len(seq)+1):
            lo = max(0,stop-16)
            events = [(t,d,[(i,p) for i,p in enumerate(paths)]) for t,d,paths in seq[lo:stop]]
            assert all(d==len(pairs) and d<=20 and d>0 and len({p for _,p in pairs})==d for _,d,pairs in events)
            result.append((len(result),sid,lo,events))
    return result


def filtered(events,k=K):
    original=tuple((d, tuple(p for _,p in row)) for _,d,row in events)
    keep=closure(original,k)
    cut=[(t,d,[(i,p) for i,p in row if p in keep]) for t,d,row in events]
    assert tuple((d,tuple(p for i,p in row)) for t,d,row in cut)==project(original,keep)
    return cut


def oracle(events,mask,k=K):
    # Independent by-file implementation with exact fractional weights.
    mentioned={p for _,_,ps in events for _,p in ps}
    active={}
    for p in mentioned:
        bits=[(Fraction(1,d),j,-i) for j,(_,d,ps) in enumerate(events) if mask>>j&1 for i,q in ps if p==q]
        if bits:
            active[p]=(sum(x[0] for x in bits),max((j,pos) for _,j,pos in bits))
    return tuple(sorted(active,key=active.get,reverse=True)[:k])


def ordering(events,mask,k=K):
    scores={}
    for j,(_,d,ps) in enumerate(events):
        if mask>>j & 1:
            value=UNIT//d
            for i,p in ps:
                scores[p]=(scores.get(p,(0,0))[0]+value,32*j+31-i)
    return tuple(sorted(scores,key=scores.get,reverse=True)[:k])


def inventory(events):
    known={}
    for j,(_,_,ps) in enumerate(events):
        for _,p in ps:
            known[p]=known.get(p,0)|(1<<j)
    return known


def extensions(n,m):
    optional=((1<<n)-1)^m
    v=optional
    while True:
        yield m|v
        if not v:break
        v=(v-1)&optional


def classes(orders,known,m):
    """Emit every observed address. 2=required, 1=conditional, 0=unreachable; last flag=absence possible."""
    always=None
    ever=set()
    positions={}
    for order in orders:
        for rank,p in enumerate(order):positions[p]=positions.get(p,0)|(1<<rank)
        if always is None: always=set(order)
        else: always.intersection_update(order)
        ever.update(order)
    assert always is not None
    return tuple((p,2 if p in always else int(p in ever), not bool(mask&m),positions.get(p,0)) for p,mask in sorted(known.items()))


def encode(vals):
    out=bytearray()
    for x in vals:
        assert x>=0
        while x>=128:
            out.append((x&127)|128)
            x>>=7
        out.append(x)
    return bytes(out)


def decode(blob):
    vals=[]
    x=shift=0
    for b in blob:
        x|=(b&127)<<shift
        if b&128:shift+=7
        else:
            vals.append(x)
            x=shift=0
    assert shift==0
    return tuple(vals)


def examples():
    # A and B can both win. B's non-winning occurrence in source 0 changes the joint ordering.
    original=[(0,2,[(0,1),(1,2)]),(1,2,[(0,2),(1,1)])]
    broken=[(0,2,[(0,1)]),original[1]]
    assert oracle(original,1,1)==(1,) and oracle(original,3,1)==(2,) and oracle(broken,3,1)==(1,)
    low=[(0,4,list(enumerate((1,2,3,4))))]
    cut=filtered(low,3)
    assert 4 in inventory(low) and 4 not in inventory(cut) and classes([oracle(low,1)],inventory(low),1)[-1]==(4,0,False,0)
    # Replacing 1/d by 1/number retained can also change the ordered winner.
    rng=random.Random(18777)
    for _ in range(5000):
        es=[]
        for j in range(3):
            p=rng.sample(range(1,8),rng.randrange(2,7))
            es.append((j,len(p),list(enumerate(p))))
        cs=filtered(es,1)
        wrong=[(j,len(ps),ps) for j,d,ps in cs]
        for m in range(1,8):
            if oracle(cs,m,1)!=oracle(wrong,m,1):
                return {"partial_edge":dict(original=original,broken=broken,mask=3),
                        "original_presence":dict(original=low,mask=1,p=4),
                        "changing_denominator":dict(original=es,projected=cs,mask=m,
                            correct=oracle(cs,m,1),wrong=oracle(wrong,m,1))}
    raise AssertionError("counterexample not found")
