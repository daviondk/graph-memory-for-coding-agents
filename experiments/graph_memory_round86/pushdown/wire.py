"""An exact application protocol over the ordinary file-to-source SQLite index."""
from dataclasses import dataclass
from itertools import product
import struct
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"graph_memory_round85"/"hybrid"))
from layout import InternPool  # registers the shared storage and index dependencies
from cache import integer, take
from server import RAW, Server


@dataclass(frozen=True)
class Predicate:
    code: int
    keys: tuple = ()

    def admits(self, key):
        if self.code == 0:
            return True
        if self.code == 5:
            return self.keys[0] <= key <= self.keys[1]
        return (key in self.keys) == (self.code in (1, 3))

    def packet(self, file):
        if self.code in (1, 2):
            gaps = (k - prev for k,prev in zip(self.keys, (-1,)+self.keys))
            payload = b"".join(integer(g) for g in gaps)
        elif self.code in (3, 4):
            bits = sum(1 << k for k in self.keys)
            payload = bits.to_bytes((bits.bit_length()+7)//8,"little")
        elif self.code == 5:
            low,high = self.keys
            payload = integer(low) + integer(high-low)
        else:
            assert self.code == 0
            payload = b""
        return file.to_bytes(8,"big") + bytes([self.code]) + integer(len(payload)) + payload


def parse(packet):
    file = int.from_bytes(packet[:8],"big")
    code = packet[8]
    size, offset = take(packet,9)
    body = packet[offset:]
    assert len(body) == size
    keys = []
    if code in (1,2):
        i, last = 0, -1
        while i < len(body):
            gap,i = take(body,i)
            assert gap > 0
            last += gap
            keys.append(last)
    elif code in (3,4):
        keys = [k for k in range(8*len(body)) if body[k//8] & (1 << (k%8))]
    elif code == 5:
        low,i = take(body,0)
        length,i = take(body,i)
        assert i == len(body)
        keys = [low,low+length]
    else:
        assert code == 0 and not body
    return file,Predicate(code,tuple(keys))


def choices(maybe,known):
    assert maybe and not set(known).intersection(maybe)
    possible = tuple(sorted(maybe))
    positives = tuple(sorted(known))
    return (Predicate(0), Predicate(1,possible),Predicate(2,positives),
            Predicate(3,possible),Predicate(4,positives),
            Predicate(5,(possible[0],possible[-1])))


def row_bytes(words):
    return 12 + (52*len(words)+7)//8


def choose(file,maybe,known):
    def cost(plan):
        redundant = sum(row_bytes(row) for k,row in known.items() if plan.admits(k))
        return len(plan.packet(file)) + redundant, plan.code
    return min(choices(maybe,known), key=cost)


def encode_rows(rows):
    return struct.pack(">I",len(rows)) + b"".join(k+struct.pack(">I",len(v))+v for k,v in rows)


def parse_rows(packet):
    count, = struct.unpack_from(">I",packet)
    rows = []
    i = 4
    for _ in range(count):
        assert len(packet) >= i+12
        key = int.from_bytes(packet[i:i+8],"big")
        size, = struct.unpack_from(">I",packet,i+8)
        body = packet[i+12:i+12+size]
        assert len(body) == size
        rows.append((key,body))
        i += 12+size
    assert len(packet)==i
    return rows


class Archive(Server):
    def __init__(self):
        super().__init__("Fused")

    def exchange(self,request):
        file,plan = parse(request)
        params = [file]
        predicate = ""
        if plan.code == 5:
            predicate = " AND p.source BETWEEN ? AND ?"
            params += [k.to_bytes(8,"big") for k in plan.keys]
        elif plan.code and plan.keys:
            operator = "IN" if plan.code in (1,3) else "NOT IN"
            predicate = f" AND p.source {operator} (" + ",".join("?" for _ in plan.keys) + ")"
            params += [k.to_bytes(8,"big") for k in plan.keys]
        elif plan.code in (1,3):
            predicate = " AND 0"
        sql = RAW.replace(" ORDER BY",predicate+" ORDER BY")
        self.active_query=True
        try:
            rows = list(self.db.execute(sql,params))
        finally:
            self.active_query=False
        return encode_rows(rows)


def exhaustive():
    """For every small ternary classification enumerate every possible hidden truth."""
    cases = 0
    for n in range(1,7):
        for states in product(range(3),repeat=n):
            maybe = {k for k,s in enumerate(states) if s==2}
            if not maybe:
                continue
            known = {k:tuple(range(k+1)) for k,s in enumerate(states) if s==1}
            plan = choose(17,maybe,known)
            options = choices(maybe,known)
            for hidden in product((False,True),repeat=len(maybe)):
                truths = known | {k:tuple(range(k+2)) for k,hit in zip(sorted(maybe),hidden) if hit}
                def actual(p):
                    packet = p.packet(17)
                    q,reconstructed = parse(packet)
                    assert q==17 and p==reconstructed and all(p.admits(k) for k in maybe)
                    return len(packet)+4+sum(row_bytes(row) for k,row in truths.items() if p.admits(k))
                assert (actual(plan),plan.code) == min((actual(p),p.code) for p in options)
                cases += 1
    # More than one ULEB byte for keys, gaps, range endpoint and bitmap size.
    for p in choices({0,128,1051},{130:(0,)}):
        assert parse(p.packet(2**52-1)) == (2**52-1,p)
    return cases
