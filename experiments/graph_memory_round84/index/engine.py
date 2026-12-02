"""Long-lived SQLite archive. Route state sees one write or request at a time."""
from collections import Counter
import sqlite3
import struct
import time

U32 = struct.Struct("<I")
SCHEMAS = {}


def layout(width):
    cached = SCHEMAS.get(width)
    if cached is None:
        cached = SCHEMAS[width] = struct.Struct(f"<{width}I")
    return cached


def direct(words, q):
    try:
        index = words.index(q)
    except ValueError:
        return None, ()
    return index, words


class Archive:
    def __init__(self, mode):
        self.mode = mode
        self.db = sqlite3.connect(":memory:")
        self.db.execute("PRAGMA page_size=4096")
        self.db.execute("CREATE TABLE source(id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
        self.has_postings = mode != "Never" and mode != "Local"
        if self.has_postings:
            self.db.execute("""CREATE TABLE ordinal(source INTEGER NOT NULL,file INTEGER NOT NULL,
                pos INTEGER NOT NULL, PRIMARY KEY(source,file)) WITHOUT ROWID""")
        self.codes, self.visits, self.dictionaries = {}, {}, {}
        self.next_id = 1

    def intern(self, vocabulary, original):
        x = vocabulary.get(original)
        if x is None:
            x = vocabulary[original] = self.next_id
            self.next_id += 1
        return x

    def build(self, key, words):
        self.db.executemany("INSERT INTO ordinal VALUES (?,?,?)", ((key, x, j) for j, x in enumerate(words)))
        self.codes[key] = layout(len(words)-1).pack(*(x ^ words[0] for x in words[1:]))

    def insert(self, key, words):
        raw = layout(len(words)).pack(*words)
        self.db.execute("INSERT INTO source VALUES (?,?)", (key, raw))
        if self.mode == "Local":
            self.codes[key] = raw
        elif self.mode == "Eager" and words:
            self.build(key, words)

    def lookup(self, key, width, q):
        if not width:
            return None, ()
        if self.mode == "Local":
            return direct(layout(width).unpack(self.codes[key]), q)
        if self.has_postings and key in self.codes:
            row = self.db.execute("SELECT pos FROM ordinal WHERE source=? AND file=?", (key, q)).fetchone()
            if row is None:
                return None, ()
            j = row[0]
            deltas = (0,) + layout(width-1).unpack(self.codes[key])
            head = q ^ deltas[j]
            return j, tuple(head ^ v for v in deltas)
        payload, = self.db.execute("SELECT payload FROM source WHERE id=?", (key,)).fetchone()
        words = layout(width).unpack(payload)
        if self.has_postings:
            completed = self.visits.get(key, 0)
            if completed == self.mode:
                self.build(key, words)
                self.visits.pop(key, None)
            else:
                self.visits[key] = completed + 1
        return direct(words, q)

    def run(self, session, event_timing=False, audit=False):
        vocab = self.dictionaries.setdefault(session["vocab"], {})
        latencies, counters = [], Counter()
        self.db.execute("BEGIN")
        for key, original, requests in session["groups"]:
            words = tuple(self.intern(vocab, x) for x in original)
            d = len(words)
            self.insert(key, words)
            # Width is public at query time; all other source contents are unavailable to lookup().
            for sequence, target in enumerate(requests):
                if event_timing:
                    start = time.perf_counter_ns()
                q = self.intern(vocab, target)
                answer = self.lookup(key, d, q)
                if event_timing:
                    latencies.append(time.perf_counter_ns()-start)
                if audit:
                    baseline = (original.index(target), words) if target in original else (None, ())
                    if answer != baseline:
                        raise ValueError(f"ordered read mismatch on {session['task']}, source {key}")
                    counters["requests"] += 1
                    counters["hits"] += bool(answer[1])
                    if d and self.mode != "Local":
                        if self.mode == "Eager" or isinstance(self.mode, int) and sequence > self.mode:
                            counters["index_reads"] += 1
                            counters["returned_ordinals"] += answer[0] is not None
                        else:
                            counters["archive_reads"] += 1
                            counters["driver_blob_bytes"] += len(words)*4
                    if isinstance(self.mode, int) and d:
                        assert (key in self.codes) == (sequence >= self.mode)
                        counters["promotions"] += sequence == self.mode
            if audit:
                counters["sources"] += 1
                counters["unqueried"] += not requests
                counters["source_words"] += d
                counters["empty"] += not d
        self.db.commit()
        return latencies, counters

    def bytes(self):
        return self.db.execute("PRAGMA page_size").fetchone()[0]*self.db.execute("PRAGMA page_count").fetchone()[0]

    def footprint(self):
        size = self.bytes()
        n, blobs = self.db.execute("SELECT count(*),coalesce(sum(length(payload)),0) FROM source").fetchone()
        if self.has_postings:
            postings = self.db.execute("SELECT count(*) FROM ordinal").fetchone()[0]
            indexed = self.db.execute("SELECT count(distinct source) FROM ordinal").fetchone()[0]
            self.db.execute("DROP TABLE ordinal")
        else:
            postings = indexed = 0
        self.db.execute("VACUUM")
        raw = self.bytes()
        return {"sources": n, "archive_bytes": blobs, "indexed_sources": indexed, "postings": postings,
                "modeled_posting_key_pos_bytes": 16 * postings, "final_bytes": size,
                "repacked_archive_bytes": raw, "additional_pages_bytes": size-raw,
                "client_bytes": sum(map(len, self.codes.values())), "client_codes": len(self.codes),
                "live_counter_count": len(self.visits), "dictionary_words": self.next_id-1}

    def close(self):
        self.db.close()

