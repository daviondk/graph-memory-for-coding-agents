"""SQLite snapshot format and exact integer decay plans, with optional boundary metering."""
from contextlib import closing
from math import lcm
import sqlite3
import struct

CODES = {1: "B", 2: "H", 4: "I", 8: "Q"}
ALL = "SELECT s.payload FROM action AS a JOIN snapshot AS s ON s.id=a.slot WHERE a.id=?"
SLOT = "SELECT slot FROM action WHERE id=?"
PLANS = ("select_full", "blob_singleton", "blob_bounds", "select_bounds")


def pack(history):
    rows = tuple(reversed(history))
    assert len(rows) <= 8 and all(0 < len(r) < 65536 and len(r) == len(set(r)) for r in rows)
    max_id = max((max(r) for r in rows), default=0)
    size = next(b for b in CODES if max_id < 1 << (8 * b))
    assert all(f >= 0 for row in rows for f in row)
    header = bytes((len(rows), size)) + struct.pack(f"<{len(rows)}H", *(len(r) for r in rows))
    return header + b"".join(struct.pack(f"<{len(r)}{CODES[size]}", *r) for r in rows)


def create(path, records):
    unique = {}
    gross = 0
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA page_size=4096")
        db.executescript("""
            CREATE TABLE snapshot(id INTEGER PRIMARY KEY, payload BLOB NOT NULL);
            CREATE TABLE action(id INTEGER PRIMARY KEY, slot INTEGER NOT NULL REFERENCES snapshot(id));
        """)
        for a, record in enumerate(records, 1):
            panel, key, history, _, _ = record
            data = pack(history)
            identity = (panel, key[0], data)
            if identity not in unique:
                slot = db.execute("INSERT INTO snapshot(payload) VALUES (?)", (data,)).lastrowid
                unique[identity] = slot
            db.execute("INSERT INTO action VALUES (?,?)", (a, unique[identity]))
            gross += len(data)
        db.commit()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        groups = [u[-1] for u in unique]
        return dict(actions=len(records), snapshots=len(groups), payload_bytes=sum(map(len,groups)),
                    header_bytes=sum(2 + 2 * p[0] for p in groups),
                    expanded_payload_bytes=gross, database_bytes=path.stat().st_size,
                    page_bytes=db.execute("PRAGMA page_size").fetchone()[0])


def open_read(path):
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA mmap_size=0")
    conn.execute("PRAGMA cache_size=-4096")
    conn.execute("BEGIN")
    return conn


def split_header(data):
    h, size = data[0], data[1]
    widths = struct.unpack_from(f"<{h}H", data, 2)
    return size, widths, 2 + 2 * h


def rows_from_bytes(data, start, size, widths):
    offset = start
    for width in widths:
        end = offset + size * width
        if size == 1:
            yield data[offset:end]
        else:
            yield struct.unpack_from(f"<{width}{CODES[size]}", data, offset)
        offset = end


def ordered(widths, rows, k, bound):
    h = len(widths)
    scale = lcm(*widths)
    decay = tuple((scale // width) << (h - a - 1) for a, width in enumerate(widths))
    remainder = sum(decay) if bound else 0
    votes = {}
    observed = []
    for a, row in enumerate(rows):
        observed.append(row)
        gain = decay[a]
        for f in row:
            votes[f] = votes.get(f, 0) + gain
        if bound:
            remainder -= gain
            if a + 1 < h and len(votes) >= k:
                order = sorted(votes, key=votes.get, reverse=True)
                scores = [votes[f] for f in order[:k + 1]]
                if len(scores) == k:
                    scores.append(0)
                if all(scores[i] - scores[i+1] > remainder for i in range(k)):
                    return tuple(order[:k]), len(observed), False
    order = sorted(votes, key=votes.get, reverse=True)
    tie = any(votes[order[i]] == votes[order[i+1]] for i in range(min(k, len(order)-1)))
    if tie:
        full = {}
        for w, row in zip(widths, observed):
            gain = scale // w
            for f in row:
                full[f] = full.get(f, 0) + gain
        # Both sorts are stable. Insertion order was newest source, then original list position.
        order.sort(key=lambda f: (votes[f], full[f]), reverse=True)
    return tuple(order[:k]), len(observed), tie


def decode_all(blob, k, bound):
    size, widths, offset = split_header(blob)
    return ordered(widths, rows_from_bytes(blob, offset, size, widths), k, bound)


def execute(db, operation, k, plan, meter=None):
    if plan in ("select_full", "select_bounds"):
        data = db.execute(ALL, (operation,)).fetchone()[0]
        if meter is not None:
            meter["select"] = 1
            meter["payload_bytes"] = len(data)
        return decode_all(data, k, plan == "select_bounds")

    slot = db.execute(SLOT, (operation,)).fetchone()[0]
    with db.blobopen("snapshot", "payload", slot, readonly=True) as blob:
        read = blob.read
        if meter is not None:
            meter.update(select=1, rowid=1, blobopen=1)
            def read(n=-1):
                data = blob.read(n)
                meter["reads"] += 1
                meter["payload_bytes"] += len(data)
                return data
        if plan == "blob_singleton" and k == 3:
            return decode_all(read(), k, False)
        h, size = read(2)
        widths = struct.unpack(f"<{h}H", read(2*h)) if h else ()
        if not h:
            return (), 0, False
        if plan == "blob_singleton":
            if widths[0] == 1:
                return (int.from_bytes(read(size), "little"),), 1, False
            data = read()
            return ordered(widths, rows_from_bytes(data, 0, size, widths), k, False)
        def rows():
            for width in widths:
                data = read(size * width)
                yield data if size == 1 else struct.unpack(f"<{width}{CODES[size]}", data)
        return ordered(widths, rows(), k, True)

