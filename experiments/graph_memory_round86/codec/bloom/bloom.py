"""An interned source LRU plus a single paid Bloom filter for evicted rows."""

from collections import Counter
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from codec import InternPool, previous
from row_storage import summarize_query


def positions(word, nbytes):
    digest = hashlib.blake2s(word.to_bytes(7, "little"), digest_size=16).digest()
    mask = 0
    for start in range(0, 16, 4):
        index = int.from_bytes(digest[start:start+4], "little") % (8*nbytes)
        mask |= 1 << index
    return mask


class BloomLRU:
    def __init__(self, nbytes, widths=(), state=b"", extra=128):
        self.nbytes = nbytes
        self.widths = list(widths)
        self.pool = InternPool(extra)
        self.pool.widths = self.widths
        self.cap = extra + sum(min(26, (d*52+7)//8) for d in self.widths)
        if state and state[0] == 2:
            assert len(state) >= 1 + nbytes
            self.mask = int.from_bytes(state[1:1+nbytes], "little")
            self.pool.image = state[1+nbytes:]
        else:
            assert not state or state[0] in (0, 1)
            self.mask = None
            self.pool.image = state
        self.metrics = Counter()
        assert self.image() == state and len(state) <= self.cap
        assert (len(self.pool.unpack()) == len(self.widths)) == (self.mask is None)

    def image(self):
        if self.mask is None:
            return self.pool.image
        return b"\x02" + self.mask.to_bytes(self.nbytes, "little") + self.pool.image

    def may_contain(self, q):
        if self.mask is None:
            return False
        requested = positions(q, self.nbytes)
        return self.mask & requested == requested

    def admit(self, key, words):
        rows = [(k, body) for k, body in self.pool.unpack() if k != key]
        rows.append((key, previous.raw(words)))
        candidate = self.pool.pack(rows)
        if len(rows) == len(self.widths) and len(candidate) <= self.cap:
            self.pool.image = candidate
            self.mask = None
            return
        mask = self.mask or 0
        while 1 + self.nbytes + len(candidate) > self.cap:
            k, body = rows.pop(0)
            for word in previous.unraw(body, self.widths[k]):
                mask |= positions(word, self.nbytes)
            candidate = self.pool.pack(rows)
        self.pool.image = candidate
        self.mask = mask
        assert len(rows) < len(self.widths)

    def write(self, words):
        self.cap += min(26, (len(words)*52+7)//8)
        self.widths.append(len(words))
        self.admit(len(self.widths)-1, words)

    def read(self, q, archive):
        rows = self.pool.unpack()
        self.metrics["reads"] += 1
        if self.mask is None:
            self.metrics["all_resident_reads"] += 1
        if self.may_contain(q):
            returned = archive.query(q)
            owned = {k for k, _ in rows}
            summarize_query(returned, owned, self.metrics)
            found = []
            for key, body in returned:
                k = int.from_bytes(key, "big")
                found.append((k, previous.unraw(body, self.widths[k])))
            if not any(k not in owned for k, _ in found):
                self.metrics["unnecessary_selects"] += 1
        else:
            found = []
            for k, body in rows:
                words = previous.unraw(body, self.widths[k])
                if q in words:
                    found.append((k, words))
            found.sort()
            if self.mask is not None:
                self.metrics["negative_filter_reads"] += 1
        for k, words in found:
            self.admit(k, words)
        return found
