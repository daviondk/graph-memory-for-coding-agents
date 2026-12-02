"""Store support groups and decode a stream using only the schema and bytes read."""
from collections import defaultdict
from fractions import Fraction


def admissible(nlists, depth, constant=60):
    return min(nlists,depth)>0 and all((s+1)*(constant+1)>s*(constant+depth)
                                      for s in range(1,nlists))


def check_layout(nlists,depth,constant=60):
    if not admissible(nlists,depth,constant):
        raise ValueError("support bands intersect, use the general retrieval plan")
    if depth>31:
        raise ValueError("rank does not fit in the five-bit layout")


def encode(lists):
    width=max(map(len,lists))
    check_layout(len(lists),width)
    ranks=defaultdict(list)
    for row in lists:
        if len(set(row))!=len(row):
            raise ValueError("a file may occur only once in each source")
        for r,f in enumerate(row,1):
            ranks[f].append(r)
    groups=[]
    for degree in range(len(lists),0,-1):
        ids=sorted(f for f,pos in ranks.items() if len(pos)==degree)
        if len(ids)>255:
            raise ValueError("group cardinality out of range")
        body=bytearray([len(ids)])
        for f in ids:
            body.extend(f.to_bytes(2,"big"))
        reservoir=bits=0
        for f in ids:
            for rank in sorted(ranks[f]):
                reservoir|=rank<<bits
                bits+=5
                if bits>=8:
                    body.append(reservoir&255)
                    reservoir>>=8
                    bits-=8
        if bits:
            body.append(reservoir)
        groups.append(bytes(body))
    return b"".join(groups)


def decode(stream,nlists,depth,k=5,constant=60):
    check_layout(nlists,depth,constant)
    def take(count):
        raw=stream.read(count)
        if len(raw)!=count:
            raise ValueError("truncated degree group")
        return raw
    candidates={}
    nranks=ngroups=id_bytes=rank_bytes=0
    for degree in range(nlists,0,-1):
        ngroups+=1
        size=take(1)[0]
        id_part=take(2*size)
        rank_part=take((size*degree*5+7)//8)
        id_bytes+=len(id_part)
        rank_bytes+=len(rank_part)
        bits=int.from_bytes(rank_part,"little")
        ids=[int.from_bytes(id_part[i:i+2],"big") for i in range(0,len(id_part),2)]
        if ids!=sorted(set(ids)):
            raise ValueError("unordered or duplicate file")
        for f in ids:
            if f in candidates:
                raise ValueError("file belongs to two groups")
            score=Fraction()
            for _ in range(degree):
                r=bits&31
                bits>>=5
                if not 1<=r<=depth:
                    raise ValueError("rank out of range")
                score+=Fraction(1,constant+r)
            candidates[f]=score
            nranks+=degree
        if bits:
            raise ValueError("nonzero padding")
        if len(candidates)>=k:
            break
    ranking=sorted(candidates,key=lambda f:(-candidates[f],f))
    return ranking[:k],dict(groups=ngroups,files=len(candidates),positions=nranks,
                            id_bytes=id_bytes,rank_bytes=rank_bytes,bytes=ngroups+id_bytes+rank_bytes,
                            id_only_bound=ngroups+id_bytes)
