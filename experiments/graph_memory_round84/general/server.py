"""Two exact physical implementations. Each read executes at most one global SELECT."""
from collections import Counter
import sqlite3

from routes import EXTRA, previous, wide

POOL = """SELECT p.source, coalesce(v.body,a.body)
          FROM posting AS p
          LEFT JOIN payload AS v ON v.source=p.source AND v.variant=p.ref
          LEFT JOIN archive AS a ON a.source=p.source AND p.ref IS NULL
          WHERE p.file=? ORDER BY p.source"""
COMPUTED = """SELECT p.source, make_reply(a.body,a.width,p.ref)
              FROM posting AS p JOIN archive AS a ON a.source=p.source
              WHERE p.file=? ORDER BY p.source"""
RAW = """SELECT p.source,a.body FROM posting AS p JOIN archive AS a
         ON a.source=p.source WHERE p.file=? ORDER BY p.source"""


def uleb_size(value):
    return max(1, (value.bit_length() + 6) // 7)


def on_read(mode, raw, d, j):
    if j is None:
        return raw
    words = previous.unraw(raw, d)
    if mode in EXTRA:
        _, state = wide.sketch(words, EXTRA[mode])
        return wide.reply(state, j)
    if mode == "Adaptive":
        return wide.tc.encode("Adaptive", words)[1][j]
    splits = previous.widths(d)
    tags = tuple(x & wide.tc.mask(n) for x, n in zip(words, splits))
    candidates = previous.matching(splits, tags, words[j])
    response = wide.tc.Writer()
    response.put(candidates.index(j), (len(candidates) - 1).bit_length())
    for i, (word, n) in enumerate(zip(words, splits)):
        if i != j:
            response.put(word >> n, wide.BITS - n)
    return response.blob()


class Server:
    def __init__(self, mode, computed=False):
        self.mode = mode
        self.computed = computed
        self.pooled = not computed and mode != "Fused"
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
           PRAGMA page_size=4096;
           CREATE TABLE archive(source BLOB PRIMARY KEY,width INTEGER NOT NULL,body BLOB NOT NULL) WITHOUT ROWID;
           CREATE TABLE posting(file INTEGER NOT NULL,source BLOB NOT NULL,ref INTEGER,
                                PRIMARY KEY(file,source)) WITHOUT ROWID;""")
        if self.pooled:
            self.db.execute("""CREATE TABLE payload(source BLOB NOT NULL,variant INTEGER NOT NULL,body BLOB NOT NULL,
                                PRIMARY KEY(source,variant)) WITHOUT ROWID""")
        self.metrics = Counter(empty_db_bytes=self.pages())
        self.active_query = False
        self.db.set_trace_callback(self._trace)
        if computed and mode != "Fused":
            self.db.create_function("make_reply", 3, self._compute, deterministic=True)

    def _trace(self, statement):
        if self.active_query and statement.lstrip().upper().startswith("SELECT"):
            self.metrics["selects"] += 1

    def _compute(self, raw, d, ref):
        if ref is not None:
            self.metrics["computed_rows"] += 1
            self.metrics["computed_raw_input_bytes"] += len(raw)
            self.metrics["computed_input_words"] += d
        return on_read(self.mode, raw, d, ref)

    def pages(self):
        return 4096 * self.db.execute("PRAGMA page_count").fetchone()[0]

    def write(self, source, words, replies):
        d = len(words)
        key = source.to_bytes(8, "big")
        self.db.execute("INSERT INTO archive VALUES(?,?,?)", (key, d, previous.raw(words)))
        if self.mode != "Fused" and d <= 4:
            return
        prepared = self.mode != "Fused" and (self.mode != "Adaptive" or d == 5)
        refs = [None] * d
        if prepared:
            if self.computed:
                refs = range(d)
            else:
                assert len(replies) == d
                variants = dict.fromkeys(replies)
                variants = {body: i for i, body in enumerate(variants)}
                self.db.executemany("INSERT INTO payload VALUES(?,?,?)",
                                    [(key, i, body) for body, i in variants.items()])
                self.metrics["unpooled_bytes"] += sum(map(len, replies))
                self.metrics["unpooled_rows"] += d
                self.metrics["variant_keys_model"] += sum(8 + uleb_size(i) for i in variants.values())
                refs = [variants[b] for b in replies]
            self.metrics["ref_bytes_model"] += sum(map(uleb_size, refs))
            self.metrics["ref_rows"] += d
        self.db.executemany("INSERT INTO posting VALUES(?,?,?)", [(q, key, ref) for q, ref in zip(words, refs)])

    def query(self, q):
        self.active_query = True
        sql = RAW if self.mode == "Fused" else COMPUTED if self.computed else POOL
        try:
            return list(self.db.execute(sql, (q,)))
        finally:
            self.active_query = False

    def finish(self):
        self.metrics["db_bytes"] = self.pages()
        records, body = self.db.execute("SELECT COUNT(*),coalesce(sum(length(body)),0) FROM archive").fetchone()
        self.metrics.update(archive_rows=records, archive_bytes=body, archive_key_bytes=8*records)
        posts, refs = self.db.execute("SELECT COUNT(*),count(ref) FROM posting").fetchone()
        assert refs == self.metrics["ref_rows"]
        self.metrics.update(postings=posts, posting_keys_model=15*posts)
        if self.pooled:
            n, b = self.db.execute("SELECT COUNT(*),coalesce(sum(length(body)),0) FROM payload").fetchone()
            self.metrics.update(variants=n, variant_blob_bytes=b)
        if self.mode != "Fused":
            assert not self.db.execute("""SELECT 1 FROM posting AS p JOIN archive AS a ON a.source=p.source
                                          WHERE a.width<=4 LIMIT 1""").fetchone()
        return dict(self.metrics)

