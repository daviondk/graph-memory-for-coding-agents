"""Lossless ordered top-three queries with optional unordered tails of a source list."""
from math import comb, perm
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"codec"))
sys.path.insert(0,str(HERE.parent/"stream"))
from binary import var, Cursor, encode as old_encode, decode as old_decode
from engine import StreamMemory


class Bits:
    def __init__(self):
        self.body=0
        self.n=0

    def put(self,x,span):
        assert 0<=x<span
        self.body|=x<<self.n
        self.n+=(span-1).bit_length()

    def pack(self):
        return self.body.to_bytes((self.n+7)//8,"little")


class BitReader:
    def __init__(self,body):
        self.data=int.from_bytes(body,"little")
        self.used=0

    def get(self,span):
        width=(span-1).bit_length()
        x=(self.data>>self.used)&((1<<width)-1)
        self.used+=width
        assert x<span
        return x


def rank_order(alphabet,ordered):
    items=list(alphabet)
    rank=0
    for p in ordered:
        index=items.index(p)
        rank=rank*len(items)+index
        items.pop(index)
    return rank,items


def unrank_order(alphabet,n,code):
    items=list(alphabet)
    digits=[]
    # The final digit was written with the smallest radix.
    for size in range(len(items)-n+1,len(items)+1):
        code,digit=divmod(code,size)
        digits.append(digit)
    assert not code
    return [items.pop(digit) for digit in reversed(digits)],items


def rank_subset(remaining,subset):
    indices=sorted(remaining.index(p) for p in subset)
    return sum(comb(idx,j) for j,idx in enumerate(indices,1))


def unrank_subset(remaining,n,code):
    indices=[]
    high=len(remaining)-1
    for j in range(n,0,-1):
        while comb(high,j)>code:
            high-=1
        indices.append(high)
        code-=comb(high,j)
        high-=1
    assert code==0
    return [remaining[i] for i in reversed(indices)]


def fields(events):
    memory=StreamMemory(max(1,len(events)),3)
    for d,ps in events:
        assert d==len(ps)
        memory.append(ps)
    hot=memory.snapshot()
    return hot["anchors"],set(hot["masks"])


def encode(events,kept,anchors=None):
    alphabet=sorted(kept)
    n=len(alphabet)
    widths=[d for d,_ in events]
    rows=[[p for p in ids if p in kept] for _,ids in events]
    parts={}
    short=any(len(row)!=d for row,d in zip(rows,widths))
    parts["header"]=bytes([int(short)+2*int(anchors is not None)])+var(len(events))
    parts["dictionary"]=var(n)+b"".join(var(p-prev) for p,prev in zip(alphabet,[0]+alphabet))
    parts["widths"]=b"".join(var(d) for d in widths)
    bits=Bits()
    used=tail_rows=0
    for j,(row,d) in enumerate(zip(rows,widths)):
        s=len(row)
        if short:
            bits.put(s,1+min(n,d))
        full=perm(n,s)
        chosen=False
        if anchors is not None and s>=2:
            a=len(anchors[j])
            tail_rows+=s-a>=2
            span=perm(n,a)*comb(n-a,s-a)
            chosen=(s-a>=2 and (s-2).bit_length()+(span-1).bit_length()<(full-1).bit_length())
            bits.put(int(chosen),2)
        if chosen:
            prefix=anchors[j]
            bits.put(a,s-1)
            part,rest=rank_order(alphabet,prefix)
            tail=set(row)-set(prefix)
            assert len(tail)==s-a
            code=part*comb(n-a,s-a)+rank_subset(rest,tail)
            bits.put(code,span)
            used+=1
        else:
            code,_=rank_order(alphabet,row)
            bits.put(code,full)
    parts["body"]=bits.pack()
    return b"".join(parts.values()),dict(chosen_rows=used,eligible_rows=tail_rows,**{k:len(v) for k,v in parts.items()})


def decode(blob):
    cur=Cursor(blob)
    tag=cur.byte()
    assert tag in range(4)
    count=cur.var()
    alphabet=[]
    last=0
    for _ in range(cur.var()):
        last+=cur.var()
        alphabet.append(last)
    widths=[cur.var() for _ in range(count)]
    n=len(alphabet)
    bits=BitReader(blob[cur.pos:])
    rows=[]
    for d in widths:
        s=bits.get(1+min(d,n)) if tag&1 else d
        if tag&2 and s>=2 and bits.get(2):
            a=bits.get(s-1)
            span=perm(n,a)*comb(n-a,s-a)
            first,second=divmod(bits.get(span),comb(n-a,s-a))
            prefix,rest=unrank_order(alphabet,a,first)
            rows.append(prefix+unrank_subset(rest,s-a,second))
        else:
            row,_=unrank_order(alphabet,s,bits.get(perm(n,s)))
            rows.append(row)
    assert len(blob)==cur.pos+(bits.used+7)//8 and bits.data>>bits.used==0
    return list(zip(widths,rows))


def varint_filtered(events,kept):
    # The identical varint codec used by R72/codec, given the exact reachable dictionary.
    projected=[(d,[p for p in ps if p in kept]) for d,ps in events]
    blob,_=old_encode(projected,"raw")
    decoded=old_decode(blob)
    assert list(zip(decoded["widths"],decoded["rows"]))==projected
    return blob
