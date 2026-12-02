"""Separate path identity from the bounded ordering information that affects top-k."""
from functools import lru_cache
from reduce import valid

MASKS=(0,1,2,3)


def shorten(depths,n,h):
    return tuple(sorted({max(0,min(k,n)-h) for k in depths}))


@lru_cache(maxsize=16384)
def indices(limits,s,a):
    length=max((*limits,*s,*a))
    chosen=valid.__wrapped__(length,0,s,a,limits,MASKS)[0]
    return (tuple(s.index(p) for p in chosen[0]),tuple(a.index(p) for p in chosen[1]))


def normalized(n,h,s,a,depths):
    limits=shorten(depths,n,h)
    width=limits[-1]
    if not width:
        return (),()
    extras=sorted({p for p in (*s,*a) if p>h+width})
    mapping={p:width+1+i for i,p in enumerate(extras)}
    signatures=tuple(tuple(mapping.get(p,p-h) for p in group) for group in (s,a))
    left,right=indices(limits,*signatures)
    return tuple(s[i] for i in left),tuple(a[j] for j in right)


@lru_cache(maxsize=16384)
def two_level(n,h,s,a,depths):
    return normalized(n,h,s,a,depths)


def original(n,h,s,a,depths):
    return valid(n,h,s,a,depths,MASKS)[0]


def separate(n,h,s,a,depths):
    left=valid(n,h,s,(),depths,(1,))[0][0]
    right=valid(n,h,(),a,depths,(2,))[0][1]
    return left,right


def cap(n,h,s,a,depths):
    width=min(2,max(0,min(max(depths),n)-h))
    return s[:width],a[:width]


def clear():
    two_level.cache_clear()
    indices.cache_clear()
    valid.cache_clear()
