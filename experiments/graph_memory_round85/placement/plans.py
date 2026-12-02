"""An equal-total-byte full-row cache and a codec-independent complete-row cache."""
from collections import Counter
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"admission"))
from cache import integer, take
from routes import Client, previous, wide


def tag_hit(mode, code, d, q):
    if mode == "PlusByte":
        depth, tags, _ = wide.inspect(code, d, 1)
        return (q & wide.tc.mask(depth)) in tags
    widths, tags = previous.uniform_tags(code, d)
    return bool(previous.matching(widths, tags, q))


def summarize_query(rows, owned, metrics):
    assert all(len(key) == 8 for key, _ in rows)
    metrics.update(sql=1, rows=len(rows), blob=sum(len(body) for _, body in rows),
                   duplicates=sum(int.from_bytes(key, "big") in owned for key, _ in rows))


class CompleteRows:
    def __init__(self, mode, budget):
        self.mode = mode
        self.budget = budget
        self.client = Client(mode)
        self.directory = b""
        self.metrics = Counter()

    def detail(self):
        order = []
        offset = 0
        while offset < len(self.directory):
            key, offset = take(self.directory, offset)
            order.append(key)
        return order

    def raw(self, key):
        return previous.unraw(self.client.codes[key], self.client.widths[key])

    def cost(self, key):
        return len(integer(key)) + (self.client.widths[key]*52+7)//8-26

    def admit(self, key, words):
        if self.cost(key) > self.budget:
            return
        order = self.detail()
        if key in order:
            order.remove(key)
        else:
            self.client.codes[key] = previous.raw(words)
        order.append(key)
        while sum(self.cost(k) for k in order) > self.budget:
            old = order.pop(0)
            raw = self.raw(old)
            if self.mode == "PlusByte":
                code = wide.sketch(raw, 1)[0]
            else:
                code = previous.uniform_encode(raw, False)[0]
            self.client.codes[old] = code
        self.directory = b"".join(integer(k) for k in order)

    def peak(self):
        sizes = [len(c) for c in self.client.codes]
        extra = len(self.directory) + sum(sizes[k]-26 for k in self.client.filtered)
        assert 0 <= extra <= self.budget
        self.metrics["peak_client"] = max(self.metrics["peak_client"], len(self.directory)+sum(sizes))

    def write(self, words):
        k = len(self.client.widths)
        self.client.write(words)
        if len(words) > 4:
            self.admit(k, words)
        self.peak()

    def read(self, q, archive):
        owned = set(self.detail())
        found = self.client.local(q, self.metrics)
        for key in owned:
            row = self.raw(key)
            if q in row:
                found[key] = row
        pending = (k for k in self.client.filtered if k not in owned)
        if any(tag_hit(self.mode,self.client.codes[k],self.client.widths[k],q) for k in pending):
            rows = archive.query(q)
            summarize_query(rows, owned, self.metrics)
            for key, body in rows:
                k = int.from_bytes(key, "big")
                if k in owned:
                    assert k in found
                else:
                    found[k] = self.client.decode(k,q,body)
        self.metrics["reads"] += 1
        for key, row in sorted(found.items()):
            if len(row) > 4:
                self.admit(key, row)
        self.peak()
        return sorted(found.items())


class RawPool:
    """All retained row bodies and the LRU directory are in the single image."""
    def __init__(self, extra):
        self.extra = extra
        self.cap = extra
        self.widths = []
        self.image = b""
        self.metrics = Counter()

    def unpack(self):
        rows = []
        offset = 0
        while offset < len(self.image):
            key, offset = take(self.image, offset)
            size = (self.widths[key]*52+7)//8
            rows.append((key, self.image[offset:offset+size]))
            offset += size
        assert offset == len(self.image)
        return rows

    def admit(self, key, words):
        body = previous.raw(words)
        item = integer(key)+body
        if len(item) > self.cap:
            return
        records = [integer(k)+v for k,v in self.unpack() if k != key]
        records.append(item)
        while sum(map(len,records)) > self.cap:
            records.pop(0)
        self.image = b"".join(records)
        assert len(self.image) <= self.cap
        self.metrics["peak_client"] = max(self.metrics["peak_client"], len(self.image))

    def write(self, words):
        d = len(words)
        self.widths.append(d)
        self.cap += min(26, (d*52+7)//8)
        self.admit(len(self.widths)-1, words)

    def read(self, q, archive):
        retained = self.unpack()
        self.metrics["reads"] += 1
        if len(retained) == len(self.widths):
            found = []
            for k, body in retained:
                words = previous.unraw(body, self.widths[k])
                if q in words:
                    found.append((k, words))
            found.sort()
        else:
            result = archive.query(q)
            summarize_query(result, {k for k,_ in retained}, self.metrics)
            found = [(int.from_bytes(key,"big"), previous.unraw(body, self.widths[int.from_bytes(key,"big")]))
                     for key, body in result]
        for k, words in found:
            self.admit(k, words)
        return found
