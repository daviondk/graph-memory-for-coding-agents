"""Self-delimiting ranked-memory records. Every original file identifier is represented in the blob."""
from collections import Counter
from math import lcm
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"slots"))
from cohorts import compile_memory,top

KINDS=("raw","filtered","cohort")


def var(value):
    if value<0:
        raise ValueError("Unsigned integer required")
    answer=bytearray()
    while value>=128:
        answer.append(128+(value&127))
        value>>=7
    answer.append(value)
    return bytes(answer)


def encode(events,kind):
    n=len(events)
    widths=[d for d,_ in events]
    mem=compile_memory(events,3) if kind!="raw" else None
    if mem:
        kept={p for by in mem["groups"].values() for values in by.values() for _,p in values}
    else:
        kept={p for _,ps in events for p in ps}
    dictionary=sorted(kept)
    ids={p:i for i,p in enumerate(dictionary)}
    fields={tag:bytearray() for tag in ("header","dictionary","source_widths","body")}
    header,dct,widths_field,body=fields.values()
    mode=KINDS.index(kind)
    dct.extend(var(len(dictionary)))
    previous=0
    for p in dictionary:
        dct.extend(var(p-previous))
        previous=p
    for width in widths:
        widths_field.extend(var(width))
    if kind!="cohort":
        rows=[[ids[p] for p in ps if p in ids] for _,ps in events]
        short=any(len(ps)!=w for w,ps in zip(widths,rows))
        mode|=int(short)<<2
        for line in rows:
            if short:
                body.extend(var(len(line)))
            for idx in line:
                body.extend(var(idx))
    else:
        sigs=sorted(mem["groups"])
        width=(n+7)//8
        diffs=[v-p for v,p in zip(sigs,[0]+sigs)]
        fixed=width*len(sigs)<sum(len(var(d)) for d in diffs)
        mode|=int(fixed)<<2
        body.extend(var(len(sigs)))
        for sig,dsig in zip(sigs,diffs):
            body.extend(sig.to_bytes(width,"little") if fixed else var(dsig))
            groups=mem["groups"][sig]
            for j in sorted(groups):
                line=groups[j]
                body.extend(var(len(line)))
                previous=0
                for position,p in line:
                    body.extend(var(position-previous))
                    body.extend(var(ids[p]))
                    previous=position
    header.extend(bytes([mode])+var(n))
    result=b"".join(fields.values())
    return result,{label:len(piece) for label,piece in fields.items()}


class Cursor:
    def __init__(self,data):
        self.data=data
        self.pos=0

    def byte(self):
        byte=self.data[self.pos]
        self.pos+=1
        return byte

    def var(self):
        value=shift=0
        while True:
            digit=self.byte()
            value|=(digit&127)<<shift
            if not digit&128:
                return value
            shift+=7


def decode(blob):
    inp=Cursor(blob)
    tag=inp.byte()
    kind=KINDS[tag&3]
    flag=bool(tag&4)
    n=inp.var()
    dictionary=[]
    prev=0
    for _ in range(inp.var()):
        prev+=inp.var()
        dictionary.append(prev)
    widths=[inp.var() for _ in range(n)]
    unit=lcm(*widths)
    weights=[unit//d for d in widths]
    if kind!="cohort":
        rows=[]
        for w in widths:
            count=inp.var() if flag else w
            rows.append([dictionary[inp.var()] for _ in range(count)])
        out=dict(kind=kind,rows=rows,weights=weights,widths=widths)
    else:
        groups={}
        sig=0
        for _ in range(inp.var()):
            if flag:
                sig=int.from_bytes(bytes(inp.byte() for _ in range((n+7)//8)),"little")
            else:
                sig+=inp.var()
            assert 0<sig<1<<n
            by_event={}
            for j in range(n):
                if sig>>j&1:
                    position=0
                    line=[]
                    for _ in range(inp.var()):
                        position+=inp.var()
                        line.append((position,dictionary[inp.var()]))
                    assert 0<len(line)<=3
                    by_event[j]=line
            groups[sig]=by_event
        out=dict(kind=kind,groups=groups,weights=weights,widths=widths,k=3)
    assert inp.pos==len(blob)
    return out


def query(state,mask):
    if state["kind"]=="cohort":
        return top(state,mask)
    score={}
    for j in range(len(state["rows"])-1,-1,-1):
        if mask>>j&1:
            for p in state["rows"][j]:
                score[p]=score.get(p,0)+state["weights"][j]
    return sorted(score,key=score.get,reverse=True)[:3]
