"""Two equal-width per-source filters with the same full-row archive and LRU."""

import hashlib
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from codec import HYBRID, InternPool, previous
from layout import Hybrid, base_code, restore, tag_hit
from row_storage import summarize_query

sys.path.insert(0, str(HERE.parent / "bloom"))
from bloom import BloomLRU


def bloom_positions(word, width):
    k = max(1, min(32, math.floor(208 * math.log(2) / width + 0.5)))
    mask = 0
    for block in range((k+7)//8):
        digest = hashlib.blake2s(word.to_bytes(7, "little") + bytes([block]), digest_size=32).digest()
        for i in range(min(k-8*block, 8)):
            position = int.from_bytes(digest[4*i:4*i+4], "little") % 208
            mask |= 1 << position
    return mask


def pack_sketch(policy, words):
    if policy == "PlusFused" or len(words) <= 4:
        return base_code(words)
    assert policy == "RowBloom"
    mask = 0
    for word in words:
        mask |= bloom_positions(word, len(words))
    return mask.to_bytes(26, "little")


class FilteredRows(Hybrid):
    def __init__(self, policy, extra):
        super().__init__("LRU")
        self.policy = policy
        self.extra = self.cap = extra

    def admit(self, key, words):
        # Equivalent LRU placement to R85; only the bytes of a wide evictee can differ.
        rows = [(k, b) for k, b in self.unpack() if k != key]
        rows.append((key, previous.raw(words)))
        size, candidate = self.try_layout(rows)
        while size > self.cap:
            k, raw = rows.pop(0)
            self.sketches[k] = pack_sketch(self.policy, previous.unraw(raw, self.widths[k]))
            size, candidate = self.try_layout(rows)
        for k, _ in rows:
            self.sketches[k] = None
        self.image = candidate
        assert size == len(self.serialize()) <= self.cap

    def write(self, words):
        self.widths.append(len(words))
        self.sketches.append(pack_sketch(self.policy, words))
        self.cap += min(26, (52*len(words)+7)//8)
        self.admit(len(self.widths)-1, words)

    def maybe(self, key, q):
        d = self.widths[key]
        sketch = self.sketches[key]
        if self.policy == "PlusFused":
            return tag_hit("PlusByte", sketch, d, q)
        target = bloom_positions(q, d)
        return int.from_bytes(sketch, "little") & target == target

    def read(self, q, archive):
        found = {}
        owned = set()
        for k, raw in self.unpack():
            owned.add(k)
            line = previous.unraw(raw, self.widths[k])
            if q in line:
                found[k] = line
        allowed = set()
        for k, sketch in enumerate(self.sketches):
            if sketch is None:
                continue
            d = self.widths[k]
            if d <= 4:
                line = previous.unraw(sketch, d)
                if q in line:
                    found[k] = line
            elif self.maybe(k, q):
                allowed.add(k)
        if allowed:
            records = archive.query(q)
            summarize_query(records, owned, self.metrics)
            for key, body in records:
                k = int.from_bytes(key, "big")
                found[k] = previous.unraw(body, self.widths[k])
        result = sorted(found.items())
        for k, line in result:
            self.admit(k, line)
        return result, allowed


def restore_plan(policy, extra, state, widths):
    if policy == "GlobalBloom16":
        return BloomLRU(16, widths, state, extra)
    if policy == "HybridLRU":
        plan = Hybrid("LRU")
        plan.extra = extra
    else:
        plan = FilteredRows(policy, extra)
    plan.widths = list(widths)
    plan.cap = extra + sum(min(26, (d*52+7)//8) for d in widths)
    full, plan.sketches = restore(state, widths)
    plan.image = plan.pack(full)
    assert plan.serialize() == state and len(state) <= plan.cap
    return plan
