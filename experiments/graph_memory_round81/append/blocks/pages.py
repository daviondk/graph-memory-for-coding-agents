"""Read exact residual-score pages until the post-append top-three set is certified."""
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from predict import top, varints, unpack


@lru_cache(maxsize=4096)
def bucket(path):
    return sha256(str(path).encode("ascii")).digest()[0] % 4


def encode(residual):
    groups = [[] for _ in range(4)]
    for path, key in sorted(residual.items()):
        groups[bucket(path)].append((path,key))
    header, pages = [], []
    for group in groups:
        cap = max((key[0] for _,key in group), default=Fraction(0))
        data = [len(group)]
        for path,(score,(event,negpos)) in group:
            data.extend((path,score.numerator,score.denominator,event,-negpos))
        blob = varints(data) if group else b""
        header.extend((cap.numerator,cap.denominator,len(blob)))
        pages.append(blob)
    return varints(header) if residual else b"", pages


def decode_page(blob):
    fields = unpack(blob)
    rows = {}
    for _ in range(next(fields)):
        path = next(fields)
        rows[path] = Fraction(next(fields),next(fields)),(next(fields),-next(fields))
    assert next(fields,None) is None
    return rows


class Input:
    def __init__(self, header, pages):
        self.header = header
        self._pages = pages
        self.loaded = []

    def read(self, b):
        assert b not in self.loaded
        self.loaded.append(b)
        return self._pages[b]


def certified(live, selected, caps):
    if not caps:
        return True
    if len(selected)<3:
        return False
    for p in selected:
        lower, latest = live[p]
        if lower <= max(caps.values()):
            return False  # an unlisted outside file might attain that bucket maximum
        for other,(score,tag) in live.items():
            if other in selected:
                continue
            upper = score + caps.get(bucket(other),0)
            if lower > upper:
                continue
            if (lower == upper and bucket(other) not in caps and bucket(p) not in caps
                    and latest > tag):
                continue
            return False
    return True


def query(initial, source, plan):
    fields = unpack(source.header)
    caps, sizes = {}, {}
    if source.header:
        for i in range(4):
            cap, size = Fraction(next(fields),next(fields)), next(fields)
            assert bool(size)==bool(cap)
            if size:
                caps[i], sizes[i] = cap, size
    assert next(fields,None) is None
    live = initial.copy()
    while caps:
        selected = top(live)
        if plan!="All" and certified(live,selected,caps):
            break
        if plan in ("Sequential","All"):
            b = min(caps)
        elif plan=="StaticMax":
            b = max(caps,key=lambda i:(caps[i],-i))
        else:
            assert plan=="Threat"
            threat = caps.copy()
            for other,(score,_) in live.items():
                block = bucket(other)
                if block in caps and other not in selected:
                    threat[block] = max(threat[block], score+caps[block])
            b = max(caps,key=lambda i:(threat[i],-i))
        data = source.read(b)
        assert len(data)==sizes[b]
        decoded = decode_page(data)
        assert all(bucket(p)==b for p in decoded) and max(v for v,_ in decoded.values())==caps[b]
        del caps[b]
        for p,(score,latest) in decoded.items():
            v,t = live.get(p,(0,(-1,0)))
            live[p] = v+score,max(t,latest)
    return top(live), source.loaded, sum(sizes[b] for b in source.loaded)
