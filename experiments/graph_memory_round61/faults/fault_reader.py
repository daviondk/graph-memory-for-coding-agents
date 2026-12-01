"""One-sided exact reconciliation after a lost local last-copy eviction notice."""
from collections import Counter
from pathlib import Path
import sys

R60 = Path(__file__).resolve().parents[2] / "graph_memory_round60"
sys.path.insert(0, str(R60 / "coverage"))
from coverage import WithEvictions, R59
from summary_cache import SketchPolicy, full, expand
from lazy_reader import EVENT, POST, varints, unpack

WIDTH = {"count": 1, "hybrid": 2, "one_less": 2, "parity": 4}
TAG = 6


def update(fields, j):
    if len(fields) == 1:
        fields[0] += 1
        return
    buckets = len(fields) // 2
    slot = 2 * (j % buckets)
    fields[slot] += 1
    fields[slot + 1] ^= j // buckets


def pack(fields, exceptions, encode=full):
    tail = encode(tuple(sorted(exceptions))) if exceptions else b""
    return bytes([TAG]) + varints(fields) + tail


def split(record, width, decode=expand):
    offset = 1
    for _ in range(width):
        while record[offset] & 128:
            offset += 1
        offset += 1
    return list(unpack(record[1:offset])), (decode(record[offset:]) if offset < len(record) else ())


def reconcile(fields, present, upper):
    """Requires present to be a subset and fields to describe the same append-only prefix."""
    observed = [0] * len(fields)
    for j in present:
        update(observed, j)
    buckets = max(1, len(fields) // 2)
    deficits = [fields[i] - observed[i] for i in range(0, len(fields), 2)]
    deficit = sum(deficits)
    if any(n < 0 or n > 1 for n in deficits):
        return None, deficit
    if deficit and len(fields) == 1:
        return None, deficit
    decoded = set(present)
    for b, n in enumerate(deficits):
        if n:
            q = fields[2*b + 1] ^ observed[2*b + 1]
            j = q*buckets + b
            if j in decoded or j >= upper:
                return None, deficit
            decoded.add(j)
    return tuple(sorted(decoded)), deficit


class FlushCache(WithEvictions):
    """Drain after every public put, exactly as the R60 reference does."""
    def put(self, *args, **kwargs):
        super().put(*args, **kwargs)
        if not self.busy:
            self.busy = True
            try:
                self.flush()
            finally:
                self.busy = False


class FaultReader(SketchPolicy):
    def __init__(self, store, hot, cap, method, suppressed):
        super().__init__(store, hot, None, cap)
        self.method = method
        self.width = WIDTH[method]
        self.suppressed = suppressed
        self.cache = FlushCache(cap)
        self.cache.busy = False
        self.cache.flush = self.drain
        self.resources = Counter()
        self.oracle = None

    encode_list = staticmethod(full)
    decode_list = staticmethod(expand)

    def audit(self, ids):
        if self.oracle is not None:
            assert tuple(ids) == tuple(self.oracle)

    def expand(self, record):
        ids = expand(record)
        self.audit(ids)
        return ids

    def recover(self, record, present):
        fields, exceptions = split(record, self.width, self.decode_list)
        ids, deficit = reconcile(fields, present.union(exceptions), self.store.next_id)
        if ids is not None:
            self.audit(ids)
        return ids, deficit

    def admit(self, f, ids, record, stats):
        self.audit(ids)
        fields = [0] * self.width
        missing = []
        for j in ids:
            update(fields, j)
            if j not in self.hot.live and (EVENT, j) not in self.cache.items:
                missing.append(j)
        if self.method == "one_less" and missing:
            missing.pop()
        alternate = pack(fields, missing, self.encode_list)
        complete = self.encode_list(ids)
        if len(alternate) < len(complete):
            return alternate
        return complete

    def unavailable(self, j, files):
        if j in self.hot.live or (EVENT, j) in self.cache.items:
            return
        self.resources["last_copy_lost"] += 1
        if j in self.suppressed:
            self.resources["suppressed_notices"] += 1
            return
        for f in files:
            key = (POST, f)
            record = self.cache.items.get(key)
            if record is None or record[0] != TAG:
                continue
            fields, exceptions = split(record, self.width, self.decode_list)
            if j not in exceptions:
                self.cache.put(key, pack(fields, (*exceptions, j), self.encode_list), refresh=False)
                self.resources["exception_insertions"] += 1

    def drain(self):
        while self.cache.pending:
            j, body = self.cache.pending.popleft()
            self.cache.pending_bytes -= len(body)
            if j not in self.hot.live and (EVENT, j) not in self.cache.items:
                self.resources["maintenance_body_bytes"] += len(body)
                self.unavailable(j, unpack(body))
        assert self.cache.pending_bytes == 0

    def after_committed(self, j, files, lost):
        for f in files:
            key = (POST, f)
            record = self.cache.items.get(key)
            if record is None:
                continue
            if record[0] != TAG:
                changed = self.encode_list((*self.decode_list(record), j))
            else:
                fields, ex = split(record, self.width, self.decode_list)
                update(fields, j)
                changed = pack(fields, ex, self.encode_list)
            self.cache.put(key, changed, refresh=False)
            self.cache.updates += 1
        for old, body in lost:
            # Avoid nested drains while a single notification is being distributed.
            self.cache.busy = True
            try:
                self.unavailable(old, body)
                self.drain()
            finally:
                self.cache.busy = False
