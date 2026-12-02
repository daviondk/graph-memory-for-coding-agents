"""Comparable SQLite snapshots with a content-derived hint or a complete stored answer."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "decay_sql"))
from physical import ALL, decode_all, open_read, pack
from singleton import full_shortcut

PLANS = ("baseline", "snapshot_hint", "action_hint", "answer")
SQL = {
    "baseline": ALL,
    "snapshot_hint": """
        SELECT s.hint, CASE WHEN s.hint IS NULL THEN s.payload END
        FROM action a JOIN snapshot s ON a.slot=s.id WHERE a.id=?
    """,
    "action_hint": """
        SELECT a.hint, CASE WHEN a.hint IS NULL THEN
          (SELECT s.payload FROM snapshot s WHERE s.id=a.slot) END
        FROM action a WHERE a.id=?
    """,
    "answer": "SELECT answer FROM action WHERE id=?",
}


def stored(plan, data):
    if plan == "baseline":
        return None
    h, size = data[:2]
    if h and data[2:4] == b"\x01\x00":
        first = 2 + 2*h
        return data[first:first + size]
    if plan == "answer":
        top = decode_all(data, 1, False)[0]
        if top:
            return top[0].to_bytes(size, "little")
    return None


def build(path, records, plan):
    assert not path.exists()
    snap_extra = ", hint BLOB" if plan == "snapshot_hint" else ""
    action_field = "answer" if plan == "answer" else "hint"
    action_extra = f", {action_field} BLOB" if plan in ("action_hint", "answer") else ""
    si = "INSERT INTO snapshot(payload,hint) VALUES (?,?)" if snap_extra else "INSERT INTO snapshot(payload) VALUES (?)"
    ai = "INSERT INTO action VALUES (?,?,?)" if action_extra else "INSERT INTO action VALUES (?,?)"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA page_size=4096")
        assert db.execute("PRAGMA journal_mode=delete").fetchone()[0] == "delete"
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN")
        db.execute(f"CREATE TABLE snapshot(id INTEGER PRIMARY KEY,payload BLOB NOT NULL{snap_extra})")
        db.execute(f"CREATE TABLE action(id INTEGER PRIMARY KEY,slot INTEGER NOT NULL REFERENCES snapshot(id){action_extra})")
        seen = {}
        for op, (panel, key, history, _, _) in enumerate(records, 1):
            data = pack(history)
            identity = (panel,key[0],data)
            saved=seen.get(identity)
            if saved is None:
                value=stored(plan,data)
                slot=db.execute(si,(data,value) if snap_extra else (data,)).lastrowid
                saved=seen[identity]=(slot,value)
            slot,value=saved
            db.execute(ai,(op,slot,value) if action_extra else (op,slot))
        db.commit()


def fetch(db, op, plan):
    if plan == "baseline":
        return full_shortcut(db, op)
    row = db.execute(SQL[plan],(op,)).fetchone()
    result = row[0]
    if result is not None:
        return (int.from_bytes(result,"little"),)
    if plan == "answer":
        return ()
    return decode_all(row[1],1,False)[0]


def table_pages(raw, root, page_size):
    # The corpus has no overflow cells (checked by payload-size bound below).
    todo = [root]
    pages = set()
    while todo:
        pg = todo.pop()
        assert pg not in pages
        pages.add(pg)
        start = (pg-1)*page_size
        page = raw[start:start+page_size]
        header = 100 if pg == 1 else 0
        kind = page[header]
        assert kind in (5,13)
        if kind == 5:
            cells = int.from_bytes(page[header+3:header+5], "big")
            todo.append(int.from_bytes(page[header+8:header+12], "big"))
            for j in range(cells):
                pos = header+12+2*j
                offset = int.from_bytes(page[pos:pos+2], "big")
                todo.append(int.from_bytes(page[offset:offset+4], "big"))
    return pages


def inspect(path, db, plan):
    ok = db.execute("PRAGMA integrity_check").fetchone()[0]
    assert ok == "ok" and not db.execute("PRAGMA foreign_key_check").fetchall()
    page_size = db.execute("PRAGMA page_size").fetchone()[0]
    assert db.execute("PRAGMA freelist_count").fetchone()[0] == 0
    count, source_bytes, max_bytes = db.execute("SELECT COUNT(*),sum(length(payload)),max(length(payload)) FROM snapshot").fetchone()
    assert max_bytes + 32 < page_size - 35
    result = dict(file_bytes=path.stat().st_size,page_size=page_size,snapshots=count,
                  full_payload=source_bytes,actions=db.execute("SELECT count(*) FROM action").fetchone()[0])
    result["fields"] = {}
    if plan != "baseline":
        table = "snapshot" if plan == "snapshot_hint" else "action"
        col = "answer" if plan == "answer" else "hint"
        nonnull, empty, amount = db.execute(
            f"SELECT count({col}),count(*)-count({col}),sum(length({col})) FROM {table}"
        ).fetchone()
        result["fields"] = dict(nonnull=nonnull, null=empty, data_bytes=amount)
    roots = dict(db.execute("SELECT name,rootpage FROM sqlite_schema WHERE type='table'"))
    roots["schema"] = 1
    data = path.read_bytes()
    tables = {name:table_pages(data,root,page_size) for name,root in roots.items()}
    assert len(set.union(*tables.values())) == sum(len(v) for v in tables.values()) == len(data)//page_size
    result["table_pages"] = {name:len(pages) for name,pages in tables.items()}
    result["query_plan"] = [s[-1] for s in db.execute("EXPLAIN QUERY PLAN "+SQL[plan],(1,))]
    return result

