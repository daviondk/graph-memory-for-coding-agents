"""Run one prospective file-hint query against the materialized SQLite memory."""
from bisect import bisect_right
from contextlib import closing
from functools import lru_cache
import gzip
import json
from math import log1p
from pathlib import Path
import sqlite3

HERE = Path(__file__).resolve().parent
FEATURES = ("current", "recency", "log_age", "log_count", "last_position_inverse",
            "best_position_inverse", "inverse_last_width", "inverse_search_rank",
            "log_confirmed_opens", "inverse_distinct_open_rank")
SCHEMA = """
CREATE TABLE files(file INTEGER PRIMARY KEY, last_search INTEGER, position INTEGER,
                   best INTEGER, width INTEGER, count INTEGER);
CREATE TABLE reads(file INTEGER PRIMARY KEY, last_start INTEGER, count INTEGER);
"""
WRITE_SEARCH = """
INSERT INTO files VALUES (?, ?, ?, ?, ?, 1)
ON CONFLICT(file) DO UPDATE SET last_search=excluded.last_search, position=excluded.position,
    best=min(files.best,excluded.best), width=excluded.width, count=files.count+1
"""
WRITE_READ = """
INSERT INTO reads VALUES (?, ?, 1)
ON CONFLICT(file) DO UPDATE SET last_start=max(reads.last_start,excluded.last_start), count=reads.count+1
"""
QUERY = """
WITH search_order AS (
    SELECT *, row_number() OVER (ORDER BY last_search DESC, position) AS sr FROM files
), read_order AS (
    SELECT file,count,row_number() OVER (ORDER BY last_start DESC) AS rr FROM reads
), features AS (
    SELECT s.file, s.sr, s.count AS seen, coalesce(r.count,0) AS opens,
           s.last_search=:step AS current, 1.0/(1+:step-s.last_search) AS recency,
           ln1p(:step-s.last_search) AS log_age, ln1p(s.count) AS log_count,
           1.0/s.position AS last_position_inverse, 1.0/s.best AS best_position_inverse,
           1.0/s.width AS inverse_last_width, 1.0/s.sr AS inverse_search_rank,
           ln1p(coalesce(r.count,0)) AS log_confirmed_opens, coalesce(1.0/r.rr,0) AS inverse_distinct_open_rank
    FROM search_order s LEFT JOIN read_order r ON r.file=s.file
)
SELECT *, %s AS score FROM features ORDER BY %s LIMIT 5
"""
EXPR = " + ".join(f":w{i} * {name}" for i, name in enumerate(FEATURES))


@lru_cache(maxsize=1)
def corpus():
    return json.loads(gzip.decompress((HERE / "sessions.json.gz").read_bytes()))


def schedule(session):
    searches, opens = session["search"], session["opens"]
    if not searches:
        return
    receipts = sorted((end,start,f) for start,end,f in opens if start > searches[0][0])
    offset = 0
    for step, (cut, row) in enumerate(searches):
        reads = []
        while offset < len(receipts) and receipts[offset][0] < cut:
            _, start, f = receipts[offset]
            reads.append((f,start))
            offset += 1
        yield step, cut, row, reads


def connect():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.create_function("ln1p", 1, log1p, deterministic=True)
    db.executescript(SCHEMA)
    return db


def ingest(db, step, row, reads):
    db.executemany(WRITE_READ, reads)
    db.executemany(WRITE_SEARCH, ((f,step,pos,pos,len(row)) for pos,f in enumerate(row,1)))


def query(db, step, method):
    w = corpus()["weights"]
    params = {"step":step} | {f"w{i}":w[name] for i,name in enumerate(FEATURES)}
    order = {"Flat":"score DESC, sr", "Search":"sr"}[method]
    rows = db.execute(QUERY % (EXPR, order), params)
    output = []
    for r in rows:
        terms = {name:r[name]*w[name] for name in FEATURES}
        output.append(dict(file=r["file"], search_rank=r["sr"], occurrences=r["seen"],
                           confirmed=r["opens"], score=r["score"], terms=terms))
    return output


def actual(session, step):
    cut = session["search"][step][0]
    starts = [s for s,e,f in session["opens"]]
    j = bisect_right(starts, cut)
    rows = session["search"]
    if j >= len(starts) or (step+1 < len(rows) and starts[j] >= rows[step+1][0]):
        return None
    return session["opens"][j][2]


def catalog():
    return [{"id":k, "panel":s["panel"], "steps":len(s["search"])} for k,s in corpus()["sessions"].items()]


def view(sid, step, method):
    session = corpus()["sessions"][sid]
    if not 0 <= step < len(session["search"]):
        raise ValueError("unavailable search")
    with closing(connect()) as db:
        for i, cut, row, reads in schedule(session):
            ingest(db, i, row, reads)
            if i == step:
                recommendation = query(db, i, method)
                files = db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
                opened = db.execute("SELECT COALESCE(SUM(count),0) FROM reads").fetchone()[0]
                return dict(tick=cut,recommendation=recommendation,files=files,opens=opened,
                            latest=row,sql=QUERY % (EXPR, "score DESC, sr" if method=="Flat" else "sr"))
    raise ValueError("unavailable search")
