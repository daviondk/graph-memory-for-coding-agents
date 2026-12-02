"""SQLite archive and compact per-source client codes for the ordered provenance experiment."""
import sqlite3

WORD_BITS = 52
MASK = (1 << WORD_BITS) - 1
KINDS = {"raw", "xor", "literal", "fused", "single", "empty"}


def pack(words):
    """52-bit unsigned big-endian words; only the final half-byte may be padding."""
    if any(w < 0 or w > MASK for w in words):
        raise ValueError("address outside the 52-bit alphabet")
    digits = "".join(f"{w:013x}" for w in words)
    return bytes.fromhex(digits + ("0" if len(words) % 2 else ""))


def unpack(code, width):
    digits = code.hex()
    if len(code) != (width * WORD_BITS + 7) // 8:
        raise ValueError("wrong packed width")
    return tuple(int(digits[n:n+13], 16) for n in range(0, width*13, 13))


class Session:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("PRAGMA page_size=4096")
        self.db.executescript("""
            CREATE TABLE archive(source INTEGER PRIMARY KEY, payload BLOB NOT NULL);
            CREATE TABLE membership(
                source INTEGER NOT NULL, file INTEGER NOT NULL,
                PRIMARY KEY(source, file)
            ) WITHOUT ROWID;
            CREATE TABLE ordinal(
                source INTEGER NOT NULL, file INTEGER NOT NULL, pos BLOB NOT NULL,
                PRIMARY KEY(source, file)
            ) WITHOUT ROWID;
        """)
        self.codes = {}
        self.widths = {}
        self.archive_bytes = self.client_bytes = 0
        self.members = self.ordinals = self.ordinal_bytes = 0
        self.reads = self.hits = self.misses = self.payload_bytes = 0
        self.empty_page_bytes = self._pages()

    def _pages(self):
        page_count = self.db.execute("PRAGMA page_count").fetchone()[0]
        page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
        return page_count * page_size

    def write(self, index, paths, kind, omit=None):
        words = tuple(paths)
        width = len(words)
        if kind not in KINDS or len(set(words)) != width:
            raise ValueError("invalid code kind or repeated source address")
        if (kind == "empty" and width != 0) or (kind == "single" and width != 1):
            raise ValueError("empty/single width mismatch")
        if kind in {"literal", "xor"} and width < 2:
            raise ValueError("specialized codes require at least two words")
        if kind == "literal" and (omit is None or not 0 <= omit < width):
            raise ValueError("literal omission index outside source")
        archive = pack(words)
        if kind == "raw":
            code = archive
        elif kind == "xor":
            code = pack(tuple(x ^ words[0] for x in words[1:]))
        elif kind == "literal":
            code = pack(words[:omit] + words[omit+1:])
        else:
            code = b""
        nbytes = ((width - 1).bit_length() + 7) // 8 if width else 0
        with self.db:
            self.db.execute("INSERT INTO archive VALUES (?, ?)", (index, archive))
            if kind == "xor":
                self.db.executemany("INSERT INTO ordinal VALUES (?, ?, ?)",
                                    ((index, w, j.to_bytes(nbytes, "big")) for j, w in enumerate(words)))
            elif kind == "fused":
                self.db.executemany("INSERT INTO membership VALUES (?, ?)", ((index, w) for w in words))
        self.codes[index], self.widths[index] = code, width
        self.archive_bytes += len(archive)
        self.client_bytes += len(code)
        if kind == "xor":
            self.ordinals += width
            self.ordinal_bytes += width * nbytes
        elif kind == "fused":
            self.members += width

    def _result(self, row):
        self.reads += 1
        if row is None:
            self.misses += 1
            return None, 0, 0
        payload, = row
        if not isinstance(payload, bytes):
            raise TypeError("expected a SQLite BLOB")
        self.hits += 1
        self.payload_bytes += len(payload)
        return payload, 1, len(payload)

    def read(self, index, q, kind, omit=None):
        if not 0 <= q <= MASK:
            raise ValueError("query outside the 52-bit alphabet")
        width, code = self.widths[index], self.codes[index]
        if not width or kind == "raw":
            words = unpack(code, width)
            return (words if q in words else ()), "local", -1, 0
        if kind == "xor":
            row = self.db.execute("SELECT pos FROM ordinal WHERE source=? AND file=?", (index, q)).fetchone()
            payload, status, size = self._result(row)
            if not status:
                return (), "ordinal", status, size
            deltas = (0,) + unpack(code, width - 1)
            first = q ^ deltas[int.from_bytes(payload, "big")]
            return tuple(first ^ x for x in deltas), "ordinal", status, size
        if kind == "literal":
            resident = unpack(code, width-1)
            byte_start = omit * 13 // 2 + 1  # SQLite substr positions are one-based.
            if q in resident:
                row = self.db.execute("SELECT substr(payload, ?, 7) FROM archive WHERE source=?",
                                      (byte_start, index)).fetchone()
                payload, status, size = self._result(row)
                if size != 7:
                    raise RuntimeError("immutable archive word missing or truncated")
                missing = int.from_bytes(payload, "big")
                missing = (missing & MASK) if omit % 2 else (missing >> 4)
                op = "missing"
            else:
                # Match exactly 13 nibbles of a 7-byte server-side slice. The adjacent
                # nibble can belong to another address and must not enter the test.
                row = self.db.execute("""
                    SELECT x'' FROM archive WHERE source=?
                    AND substr(hex(substr(payload, ?, 7)), ?, 13)=?
                """, (index, byte_start, 1 + omit % 2, f"{q:013X}")).fetchone()
                _, status, size = self._result(row)
                if not status:
                    return (), "membership", status, size
                op, missing = "membership", q
            return resident[:omit] + (missing,) + resident[omit:], op, status, size
        if kind == "single":
            row = self.db.execute("SELECT x'' FROM archive WHERE source=? AND payload=?",
                                  (index, pack((q,)))).fetchone()
            _, status, size = self._result(row)
            return ((q,) if status else ()), "singleton", status, size
        if kind == "fused":
            row = self.db.execute("""
                SELECT payload FROM archive WHERE source=?
                AND EXISTS (SELECT 1 FROM membership WHERE source=archive.source AND file=?)
            """, (index, q)).fetchone()
            payload, status, size = self._result(row)
            return (unpack(payload, width) if status else ()), "fused", status, size
        raise ValueError(f"unrecognized nonempty source kind {kind!r}")

    def stats(self):
        # Inspect the rows actually written. These accounting queries do not serve
        # client lookups and are excluded from read_statements and wire bytes.
        n_ord, ordinal_octets = self.db.execute(
            "SELECT count(*), coalesce(sum(length(pos)), 0) FROM ordinal").fetchone()
        n_mem, = self.db.execute("SELECT count(*) FROM membership").fetchone()
        archive_octets, = self.db.execute("SELECT coalesce(sum(length(payload)), 0) FROM archive").fetchone()
        if (n_ord, ordinal_octets, n_mem, archive_octets) != (
                self.ordinals, self.ordinal_bytes, self.members, self.archive_bytes):
            raise RuntimeError("archive write counters disagree with SQLite contents")
        return {"sources": len(self.widths), "client_bytes": self.client_bytes,
                "archive_bytes": self.archive_bytes, "membership_postings": self.members,
                "ordinal_postings": self.ordinals, "postings": self.members + self.ordinals,
                "ordinal_bytes": ordinal_octets, "logical_key_bytes": 15*(self.members + self.ordinals),
                "page_bytes": self._pages(), "empty_page_bytes": self.empty_page_bytes,
                "read_statements": self.reads, "positive_rows": self.hits,
                "absent_rows": self.misses, "payload_bytes": self.payload_bytes}

    def close(self):
        self.db.close()
