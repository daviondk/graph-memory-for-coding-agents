"""Online, byte-accounted caches for immutable ordered search results."""
from collections import Counter
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
R84 = HERE.parents[1] / "graph_memory_round84"
sys.path.insert(0, str(R84 / "general"))
from routes import Client, previous, wide

MODES = ("None", "QueryMemo", "Write", "Read", "Both", "Anchor")


def integer(value):
    out = bytearray()
    while value >= 128:
        out.append(128 | (value & 127))
        value >>= 7
    out.append(value)
    return bytes(out)


def take(data, index):
    value = shift = 0
    while index < len(data):
        byte = data[index]
        index += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, index
        shift += 7
    raise ValueError("truncated integer")


def encode_memo(entries):
    data = bytearray()
    for q, rows in entries:
        data.extend(q.to_bytes(7, "big"))
        data.extend(integer(len(rows)))
        for key, body in rows:
            data.extend(integer(key))
            data.extend(integer(len(body)))
            data.extend(body)
    return bytes(data)


def decode_memo(data):
    entries = []
    offset = 0
    while offset < len(data):
        assert offset + 7 <= len(data)
        q = int.from_bytes(data[offset:offset+7], "big")
        size, offset = take(data, offset+7)
        rows = []
        for _ in range(size):
            key, offset = take(data, offset)
            length, offset = take(data, offset)
            assert offset + length <= len(data)
            rows.append((key, data[offset:offset+length]))
            offset += length
        entries.append((q, rows))
    return entries


class Cache:
    """Only meta and client.codes contain retained cache data. Scratch dies after an action."""
    def __init__(self, mode, budget):
        self.mode = mode
        self.budget = budget
        self.client = Client("PlusByte")
        self.meta = b""
        self.metrics = Counter()

    def full(self):
        items = []
        offset = 0
        while offset < len(self.meta):
            key, offset = take(self.meta, offset)
            anchor = None
            if self.mode == "Anchor":
                anchor, offset = take(self.meta, offset)
            items.append((key, anchor))
        return items

    def metadata(self, items):
        return b"".join(integer(key) + (integer(anchor) if self.mode == "Anchor" else b"")
                        for key, anchor in items)

    def update_meta(self, data):
        if self.meta != data:
            self.metrics["metadata_bytes_written"] += len(data)
            self.meta = data

    def observe_size(self):
        extra = len(self.meta) + sum(len(self.client.codes[k])-26 for k in self.client.filtered)
        assert 0 <= extra <= self.budget
        self.metrics["peak_extra"] = max(self.metrics["peak_extra"], extra)

    def words(self, key):
        return previous.unraw(self.client.codes[key], self.client.widths[key])

    def resident_size(self, items):
        return len(self.metadata(items)) + sum((52*self.client.widths[k]+7)//8-26 for k, _ in items)

    def admit(self, key, words, anchor=None):
        descriptor = (key, anchor)
        if self.resident_size([descriptor]) > self.budget:
            return
        items = self.full()
        was_full = any(k == key for k, _ in items)
        items = [(k, pos) for k, pos in items if k != key]
        items.append(descriptor)
        while self.resident_size(items) > self.budget:
            evicted, _ = items.pop(0)
            code, _ = wide.sketch(self.words(evicted), 1)
            self.client.codes[evicted] = code
            self.metrics["evictions"] += 1
            self.metrics["replacement_bytes_written"] += len(code)
        if not was_full:
            raw = previous.raw(words)
            self.client.codes[key] = raw
            self.metrics["admissions"] += 1
            self.metrics["replacement_bytes_written"] += len(raw)
        self.update_meta(self.metadata(items))

    def remember(self, q, rows):
        entries = decode_memo(self.meta)
        entry = (q, rows)
        if len(encode_memo([entry])) > self.budget:
            return
        entries = [(k, v) for k, v in entries if k != q]
        entries.append(entry)
        while len(encode_memo(entries)) > self.budget:
            entries.pop(0)
            self.metrics["evictions"] += 1
        self.update_meta(encode_memo(entries))

    def write(self, words):
        key = len(self.client.widths)
        self.client.write(words)
        if len(words) > 4:
            if self.mode == "QueryMemo":
                entries = decode_memo(self.meta)
                self.metrics["memo_keys_tested_on_write"] += len(entries)
                kept = [entry for entry in entries if entry[0] not in words]
                self.metrics["invalidations"] += len(entries)-len(kept)
                self.update_meta(encode_memo(kept))
            elif self.mode in ("Write", "Both"):
                self.admit(key, words)
            elif self.mode == "Anchor":
                for old, pos in reversed(self.full()):
                    q = self.words(old)[pos]
                    self.metrics["anchors_tested_on_write"] += 1
                    if q in words:
                        self.admit(key, words, words.index(q))
                        break
        self.observe_size()

    def read(self, q, server):
        memo = self.mode == "QueryMemo"
        full = {} if memo else dict(self.full())
        saved = dict(decode_memo(self.meta)).get(q) if memo else None
        found = self.client.local(q, self.metrics)
        for key in full:
            words = self.words(key)
            self.metrics["full_sources_checked"] += 1
            if q in words:
                found[key] = words
        rows = []
        if saved is not None:
            rows = saved
            self.metrics["memo_hits"] += 1
        else:
            for key in self.client.filtered:
                if key in full:
                    continue
                d = self.client.widths[key]
                depth, tags, _ = wide.inspect(self.client.codes[key], d, 1)
                self.metrics["sketches_checked"] += 1
                if (q & wide.tc.mask(depth)) in tags:
                    result = server.query(q)
                    rows = [(int.from_bytes(k, "big"), blob) for k, blob in result]
                    assert all(len(k) == 8 for k, _ in result)
                    self.metrics.update(sql=1, rows=len(rows), blob=sum(len(b) for _, b in rows),
                                        duplicate_rows=sum(k in full for k, _ in rows))
                    break
        for key, body in rows:
            if key in full:
                assert key in found
                check_code, _ = wide.sketch(found[key], 1)
                assert wide.recover(check_code, len(found[key]), q, body, 1) == found[key]
            else:
                found[key] = self.client.decode(key, q, body)
        if memo:
            self.remember(q, rows)
        elif self.mode != "None":
            for key, words in sorted(found.items()):
                if len(words) > 4 and (self.mode != "Write" or key in full):
                    self.admit(key, words, words.index(q) if self.mode == "Anchor" else None)
        self.metrics["reads"] += 1
        self.observe_size()
        return sorted(found.items())
