"""Decode hybrid layouts from a single byte stream, with no access to the live cache."""
from collections import Counter
import random

from layout import Hybrid, wide


def varint(data, pos):
    start=pos
    value=0
    while True:
        byte=data[pos]
        value |= (byte & 127) << (7*(pos-start))
        pos+=1
        if byte<128:
            assert pos==start+1 or byte>0
            return value,pos


def words52(data, count):
    assert len(data)==(count*52+7)//8
    acc=int.from_bytes(data,"big")
    pad=8*len(data)-52*count
    assert acc & ((1<<pad)-1)==0
    return tuple((acc>>(pad+52*i)) & ((1<<52)-1) for i in reversed(range(count)))


def cold_decode(data, widths):
    if not widths:
        assert data==b""
        return {},{}
    tag=data[0]
    if tag in (0,1):
        pool=data
        tail=b""
    elif tag==2:
        pool=b""
        tail=data[1:]
    else:
        assert tag==3
        n,start=varint(data,1)
        pool=data[start:start+n]
        tail=data[start+n:]
    full={}
    if pool:
        off=1
        if pool[0]==1:
            count,off=varint(pool,off)
            n=(count*52+7)//8
            dictionary=words52(pool[off:off+n],count)
            assert dictionary==tuple(sorted(set(dictionary)))
            off+=n
            bits=(count-1).bit_length()
        else:
            assert pool[0]==0
        while off<len(pool):
            key,off=varint(pool,off)
            assert key not in full and key<len(widths)
            d=widths[key]
            if pool[0]==0:
                n=(d*52+7)//8
                full[key]=words52(pool[off:off+n],d)
            else:
                n=(bits*d+7)//8
                value=int.from_bytes(pool[off:off+n],"little")
                assert not value>>(d*bits)
                full[key]=tuple(dictionary[(value>>(j*bits)) % (1<<bits)] for j in range(d))
            off+=n
        assert off==len(pool)
    caps={}
    off=0
    for k,d in enumerate(widths):
        if k not in full:
            n=min(26,(52*d+7)//8)
            caps[k]=tail[off:off+n]
            assert len(caps[k])==n
            off+=n
    assert off==len(tail)
    return full,caps


def main():
    if not __debug__:
        raise ValueError("run without -O")
    rng=random.Random(85191)
    counts=Counter()
    for mode in ("LRU","MaxSaving"):
        plan=Hybrid(mode)
        history=[]
        for i in range(153):
            if i<18:
                row=tuple(range(5+(i%3)))
            elif i in (27,112,149):
                row=tuple(range(211))
            else:
                row=tuple(rng.sample(range(1<<52),1+(i%23)))
            history.append(row)
            plan.write(row)
            for _ in range(2):
                k=rng.randrange(len(history))
                plan.admit(k,history[k])
                state=plan.serialize()
                full,parts=cold_decode(state,list(map(len,history)))
                assert all(history[k]==x for k,x in full.items())
                assert len(full)+len(parts)==len(history)
                assert len(state)<=128+sum(min(26,(len(s)*52+7)//8) for s in history)
                for k,code in parts.items():
                    x=history[k]
                    if len(x)<=4:
                        assert words52(code,len(x))==x
                    else:
                        expected,saved=wide.sketch(x,1)
                        assert code==expected
                        j=i%len(x)
                        assert wide.recover(code,len(x),x[j],wide.reply(saved,j),1)==x
                counts[state[0]]+=1
    # All-sketch states and a mixed state with an empty-valued numeric file are legal.
    assert cold_decode(bytes([2])+bytes(7),[1])==({},{0:bytes(7)})
    assert {0,1,3} <= counts.keys()
    print("Independently decoded",sum(counts.values()),"synthetic charged layouts; outer types",dict(counts))


if __name__=="__main__":
    main()
