"""Exact top-k projection of two ordered graph evidence streams."""
import sqlite3
import struct
from time import perf_counter_ns

PLANS = ("eager", "protected", "conditional", "packed", "materialized")
LAYOUT = {"eager":"separate","protected":"separate","conditional":"separate",
          "packed":"packed","materialized":"materialized"}


def combine(first, second):
    return tuple(dict.fromkeys((*first,*second)))[:2]


def encode(values):
    return struct.pack(f"<{len(values)}I", *values)


def decode(payload):
    return struct.unpack(f"<{len(payload)//4}I", payload)


def top(pool, keep, promoted, depth):
    limit = min(depth, pool)
    if limit <= keep:
        return tuple(range(1,limit+1))
    added = promoted[:limit-keep]
    out = list(range(1,keep+1))
    out.extend(added)
    candidate = keep+1
    while len(out) < limit:
        if candidate not in added:
            out.append(candidate)
        candidate += 1
    return tuple(out)


def full(record, depth):
    _,pool,keep,search,imports = record
    chosen = []
    for value in (*search,*imports):
        if value not in chosen and len(chosen)<2:
            chosen.append(value)
    return tuple((list(range(1,keep+1)) + chosen +
                  [i for i in range(keep+1,pool+1) if i not in chosen])[:depth])


def create(path, records, layout):
    start = perf_counter_ns()
    db = sqlite3.connect(path)
    db.execute("PRAGMA page_size=4096")
    db.execute("PRAGMA journal_mode=DELETE")
    db.execute("PRAGMA synchronous=FULL")
    if layout == "separate":
        db.execute("CREATE TABLE evidence(id INTEGER PRIMARY KEY, edges BLOB NOT NULL)")
        for i,_,_,s,a in records:
            db.execute("INSERT INTO evidence VALUES(?,?)",(2*i,encode(s)))
            db.execute("INSERT INTO evidence VALUES(?,?)",(2*i+1,encode(a)))
    elif layout == "packed":
        db.execute("CREATE TABLE evidence(id INTEGER PRIMARY KEY, search BLOB NOT NULL, imports BLOB NOT NULL)")
        for i,_,_,s,a in records:
            db.execute("INSERT INTO evidence VALUES(?,?,?)",(i,encode(s),encode(a)))
    else:
        db.execute("CREATE TABLE evidence(id INTEGER PRIMARY KEY, edges BLOB NOT NULL)")
        for i,_,_,s,a in records:
            db.execute("INSERT INTO evidence VALUES(?,?)",(i,encode(combine(s,a))))
    db.commit()
    elapsed = perf_counter_ns()-start
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db,elapsed


def serve(db, plan, cases, depth, meter=None):
    """Populate full top-k lists before timing stops; telemetry is collected separately."""
    def take(key, packed=False):
        sql = "SELECT search,imports FROM evidence WHERE id=?" if packed else "SELECT edges FROM evidence WHERE id=?"
        row = db.execute(sql,(key,)).fetchone()
        if meter is not None:
            meter[0] += 1
            meter[1] += sum(map(len,row))
        return tuple(decode(blob) for blob in row)
    replies = []
    for i,pool,keep in cases:
        available = min(2, max(0, min(depth,pool)-keep))
        if plan != "eager" and not available:
            edit = ()
        elif plan == "packed":
            s,a = take(i,packed=True)
            edit = combine(s,a)
        elif plan == "materialized":
            edit, = take(i)
        else:
            s, = take(2*i)
            if plan == "conditional" and len(s) >= available:
                edit = s
            else:
                a, = take(2*i+1)
                edit = combine(s,a)
        replies.append(top(pool,keep,edit,depth))
    return replies
