"""Canonical binary encodings for the positive incidence matrix of the latest eight events."""
from collections import Counter, defaultdict
from math import lcm

METHODS=("row","column","pattern")
OBJECTIVES=("count","half","size","selection")
UNIT=lcm(*(n*(n+1) for n in range(1,64)))


def nat(value):
    assert value>=0
    data=bytearray()
    while value>=128:
        data.append((value&127)|128)
        value>>=7
    data.append(value)
    return bytes(data)


class Reader:
    def __init__(self,body):
        self.body=body
        self.i=0

    def number(self):
        value=shift=0
        while self.i<len(self.body):
            b=self.body[self.i]
            self.i+=1
            value|=(b&127)<<shift
            if b<128:
                return value
            shift+=7
        raise ValueError("truncated integer")

    def byte(self):
        value=self.body[self.i]
        self.i+=1
        return value

    def gaps(self):
        last=-1
        ids=[]
        for _ in range(self.number()):
            last+=1+self.number()
            ids.append(last)
        return ids

    def done(self):
        if self.i!=len(self.body):
            raise ValueError("unexpected suffix")


def gap_list(ids):
    ids=sorted(ids)
    data=bytearray(nat(len(ids)))
    last=-1
    for i in ids:
        data+=nat(i-last-1)
        last=i
    return data


def from_slots(slots):
    result=Counter()
    for age,members in enumerate(slots):
        for i in members:
            result[i]|=1<<age
    return dict(result)


def compress(masks,method):
    ordered=sorted(masks)
    if method=="column":
        return gap_list(ordered)+bytes(masks[i] for i in ordered)
    if method=="row":
        rows=[[i for i in ordered if masks[i]&(1<<age)] for age in range(8)]
        occupied=sum(bool(r)<<k for k,r in enumerate(rows))
        return bytes([occupied])+b"".join(gap_list(r) for r in rows if r)
    if method!="pattern":
        raise ValueError(method)
    groups=defaultdict(list)
    for i in ordered:
        groups[masks[i]].append(i)
    return nat(len(groups))+b"".join(bytes([key])+gap_list(groups[key]) for key in sorted(groups))


def expand(body,method):
    reader=Reader(body)
    if method=="column":
        ids=reader.gaps()
        result={i:reader.byte() for i in ids}
    elif method=="row":
        occupied=reader.byte()
        result=from_slots([reader.gaps() if occupied&(1<<k) else () for k in range(8)])
    elif method=="pattern":
        result={}
        for _ in range(reader.number()):
            mark=reader.byte()
            for i in reader.gaps():
                assert i not in result
                result[i]=mark
    else:
        raise ValueError(method)
    reader.done()
    assert all(1<=bits<=255 for bits in result.values())
    return result


def rankings(masks,pool,prior,anchor):
    fanout=[sum(bool(bits&(1<<j)) for bits in masks.values()) for j in range(8)]
    def score(bits,kind):
        if kind=="count":
            return bits.bit_count()
        if kind=="half":
            return sum(1<<(7-j) for j in range(8) if bits&(1<<j))
        if kind=="size":
            return sum(UNIT//n for j,n in enumerate(fanout) if bits&(1<<j))
        return sum(UNIT//(n*(n+1)) for j,n in enumerate(fanout) if bits&(1<<j))
    out={}
    for kind in OBJECTIVES:
        scored={f:score(bits,kind) for f,bits in masks.items()}
        best=sorted((f for f in pool if f!=anchor),key=lambda f:(-scored.get(f,0),-prior[f],f))[:8]
        out[kind]=[(f,scored.get(f,0)) for f in best]
    return out


def adaptive(masks):
    bodies=[compress(masks,m) for m in METHODS]
    chosen=min(range(3),key=lambda i:(len(bodies[i]),i))
    return bytes([chosen])+bodies[chosen]
