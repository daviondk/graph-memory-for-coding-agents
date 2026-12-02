"""Execute a single immutable-source provenance query on three independent SQLite layouts."""
import json
from pathlib import Path
import sqlite3

HERE = Path(__file__).resolve().parent
SOURCE = json.loads((HERE / "source.json").read_text(encoding="utf-8"))
DOMAIN = 1 << 52
MULT = 0x9E3779B97F4A7
OFFSET = 0x243F6A8885A31
PLANS = ("xor", "literal", "fused")
QUERIES = {
    "ordinal": "SELECT ordinal FROM positions WHERE source = :source AND file = :file",
    "missing": "SELECT substr(words, 1, 7) FROM archive WHERE source = :source",
    "membership": """SELECT X'' FROM archive WHERE source = :source
  AND substr(hex(substr(words, 1, 7)), 1, 13) = :file_hex""",
    "fused": """SELECT words FROM archive WHERE source = :source
  AND EXISTS (SELECT 1 FROM membership
              WHERE source = :source AND file = :file)""",
}


def mapped(value):
    return (value * MULT + OFFSET) % DOMAIN


def pack(words):
    digits = "".join(f"{word:013x}" for word in words)
    return bytes.fromhex(digits + ("0" if len(digits) % 2 else ""))


def unpack(blob, count):
    digits = blob.hex()
    return [int(digits[13*i:13*i+13], 16) for i in range(count)]


def recover(plan, code, payload, query):
    if payload is None:
        return []
    if plan == "fused":
        return unpack(payload, 5)
    local = unpack(code, 4)
    if plan == "literal":
        omitted = query if not payload else unpack(payload, 1)[0]
        return [omitted, *local]
    deltas = [0, *local]
    ordinal = int.from_bytes(payload, "big")
    anchor = query ^ deltas[ordinal]
    return [anchor ^ delta for delta in deltas]


def execute(plan, query):
    words = [mapped(p) for p in SOURCE["paths"]]
    src = SOURCE["source"]
    archive = pack(words)
    params = {"source": src}
    if plan == "xor":
        client = pack([word ^ words[0] for word in words[1:]])
        operation = "ordinal"
    elif plan == "literal":
        client = pack(words[1:])
        operation = "missing" if query in unpack(client, 4) else "membership"
    elif plan == "fused":
        client = b""
        operation = "fused"
    else:
        raise ValueError("Unknown storage plan")
    if operation in ("fused", "ordinal"):
        params["file"] = query
    elif operation == "membership":
        params["file_hex"] = f"{query:013X}"
    sql = QUERIES[operation]
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE archive (source INTEGER PRIMARY KEY, words BLOB NOT NULL);
            CREATE TABLE positions (source INTEGER NOT NULL, file INTEGER NOT NULL, ordinal BLOB NOT NULL,
                                    PRIMARY KEY(source, file)) WITHOUT ROWID;
            CREATE TABLE membership (source INTEGER NOT NULL, file INTEGER NOT NULL,
                                     PRIMARY KEY(source, file)) WITHOUT ROWID;
        """)
        bytes_per_page = conn.execute("PRAGMA page_size").fetchone()[0]
        empty_pages = conn.execute("PRAGMA page_count").fetchone()[0]
        conn.execute("INSERT INTO archive VALUES (?, ?)", (src, archive))
        if plan == "xor":
            conn.executemany("INSERT INTO positions VALUES (?, ?, ?)",
                             [(src, word, bytes([j])) for j, word in enumerate(words)])
        if plan == "fused":
            conn.executemany("INSERT INTO membership VALUES (?, ?)", [(src, word) for word in words])
        posting_count = conn.execute("SELECT (SELECT COUNT(*) FROM positions) + (SELECT COUNT(*) FROM membership)").fetchone()[0]
        ordinal_bytes = conn.execute("SELECT coalesce(sum(length(ordinal)), 0) FROM positions").fetchone()[0]
        physical_pages = conn.execute("PRAGMA page_count").fetchone()[0]
        access = [row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql, params)]
        row = conn.execute(sql, params).fetchone()
        payload = None if row is None else row[0]
        assert payload is None or type(payload) is bytes
        decoded = recover(plan, client, payload, query)
    finally:
        conn.close()
    expected = words if query in words else []
    assert decoded == expected
    payload_bytes = 0 if payload is None else len(payload)
    position_arg = int(operation in ("missing", "membership"))
    request_bytes = 8 + 7 * int(operation != "missing") + 2 * position_arg
    return dict(plan=plan, operation=operation, row=row is not None, payload_bytes=payload_bytes,
                payload_hex=None if payload is None else payload.hex(), caller_bytes=len(pack(decoded)),
                answer=[f"{v:013x}" for v in decoded], response_with_status=1 + payload_bytes,
                roundtrip_model=request_bytes + 1 + payload_bytes, sql=sql, bindings=params,
                access=access, client_hex=client.hex(), client_bytes=len(client),
                archive_bytes=len(archive), posting_count=posting_count, key_model=15*posting_count,
                ordinal_bytes=ordinal_bytes, page_bytes=bytes_per_page*physical_pages,
                empty_schema_bytes=bytes_per_page*empty_pages)


def scenario(selected):
    if selected not in SOURCE["selected"]:
        raise ValueError("Choose retained, omitted or miss.")
    step = SOURCE["selected"][selected]
    path = dict(SOURCE["reads"])[step]
    query = mapped(path)
    return dict(selected=selected, step=step, path=path, query=f"{query:013x}",
                source=SOURCE["source"], session=SOURCE["session"],
                files=[dict(alias=f"F{p}", address=f"{mapped(p):013x}") for p in SOURCE["paths"]],
                plans=[execute(plan, query) for plan in PLANS])
