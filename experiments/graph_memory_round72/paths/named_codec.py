"""Byte formats, including an independently decodable filename dictionary for each session."""
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"order_codec"))
from encode import encode,decode,var,Cursor,fields
from cohorts import compile_memory


def frontcode(names):
    previous=b""
    data=bytearray(var(len(names)))
    for name in names:
        shared=0
        while shared<min(len(name),len(previous)) and name[shared]==previous[shared]:
            shared+=1
        tail=name[shared:]
        data.extend(var(shared)+var(len(tail))+tail)
        previous=name
    return bytes(data)


def frontread(cur):
    out=[]
    last=b""
    for _ in range(cur.var()):
        n=cur.var()
        size=cur.var()
        assert n<=len(last) and cur.pos+size<=len(cur.data)
        name=last[:n]+cur.data[cur.pos:cur.pos+size]
        cur.pos+=size
        assert name.decode("utf-8") and (not out or name>last)
        out.append(name)
        last=name
    return out


def deltas(indices):
    prev=0
    data=bytearray(var(len(indices)))
    for i in indices:
        data.extend(var(i-prev))
        prev=i
    return bytes(data)


def membership(n,ids):
    pool=set(ids)
    if len(pool)==n:
        return b"\x00"
    bitset=sum(1<<p for p in pool).to_bytes((n+7)//8,"little")
    omitted=sorted(set(range(n))-pool)
    return min((b"\x01"+bitset,b"\x02"+deltas(sorted(pool)),b"\x03"+deltas(omitted)),key=len)


def members(cur,n):
    tag=cur.byte()
    if tag==0:
        return list(range(n))
    if tag==1:
        mask=int.from_bytes(bytes(cur.byte() for _ in range((n+7)//8)),"little")
        assert mask>>n==0
        return [i for i in range(n) if mask>>i&1]
    assert tag in (2,3)
    acc=0
    direct=set()
    for _ in range(cur.var()):
        acc+=cur.var()
        assert acc<n and acc not in direct
        direct.add(acc)
    return sorted(direct if tag==2 else set(range(n))-direct)


def pools(events):
    raw={x for _,row in events for x in row}
    _,exact=fields(events)
    cohort={p for by in compile_memory(events,3)["groups"].values() for group in by.values() for _,p in group}
    assert exact<=cohort<=raw
    return dict(raw=raw,cohort=cohort,exact=exact)


def pack(events,catalog,keep,shared):
    old,lens=encode(events,keep)
    h=lens["header"]
    d=lens["dictionary"]
    lookup=frontcode(catalog if shared else [catalog[p] for p in sorted(keep)])
    subset=membership(len(catalog),keep) if shared else b""
    # The containing format tag identifies the standalone/shared layout for a decoder.
    tag=bytes([int(shared)])
    state=tag+lookup+subset+old[:h]+old[h+d:]
    parts=dict(format=1,catalog=len(lookup),membership=len(subset),header=h,widths=lens["widths"],body=lens["body"])
    assert len(state)==sum(parts.values())
    return state,parts


def unpack(state):
    cur=Cursor(state)
    shared=cur.byte()
    assert shared in (0,1)
    catalog=frontread(cur)
    names=[catalog[i] for i in members(cur,len(catalog))] if shared else catalog
    start=cur.pos
    flags=cur.byte()
    cur.var()
    assert flags in (0,1)
    # Reuse the ordered rank decoder with the implicit 0..n-1 local alphabet.
    internal=state[start:cur.pos]+deltas(range(len(names)))+state[cur.pos:]
    recovered=decode(internal)
    return [(d,[names[p] for p in row]) for d,row in recovered]
