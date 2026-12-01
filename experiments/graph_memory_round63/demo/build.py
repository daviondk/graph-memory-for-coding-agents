"""Rebuild the bundled read-only examples from the previously frozen R63 research panel."""
import argparse
from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from demo import encode_ids, pack

HERE = Path(__file__).resolve().parent
SAMPLES = (
    ("w3lib", "scrapy/w3lib", 245, "tests/test_encoding.py", "5423e0a72a4d845b6d3f8dad19700a93887bda2b"),
    ("hpack", "python-hyper/hpack", 87, "hpack/hpack.py", "842b8bc4ebf2e0627e30744953dbce4735f6b443"),
    ("atomicwrites", "untitaker/python-atomicwrites", 97, "atomicwrites/__init__.py", "76818b3a56b0bb87dfb11e93f02b46baba47e550"),
)

SCHEMA = """
PRAGMA page_size=1024;
CREATE TABLE cases(id TEXT PRIMARY KEY,repo TEXT,prefix INTEGER,sha TEXT,anchor INTEGER) WITHOUT ROWID;
CREATE TABLE catalog(c TEXT,f INTEGER,path TEXT,PRIMARY KEY(c,f)) WITHOUT ROWID;
CREATE TABLE event(c TEXT,step INTEGER,sha TEXT,body BLOB,PRIMARY KEY(c,step)) WITHOUT ROWID;
CREATE TABLE recent(c TEXT,slot INTEGER,body BLOB,PRIMARY KEY(c,slot)) WITHOUT ROWID;
CREATE TABLE masks(c TEXT PRIMARY KEY,body BLOB) WITHOUT ROWID;
CREATE TABLE posting(c TEXT PRIMARY KEY,occupancy INTEGER,refs BLOB) WITHOUT ROWID;
"""


def fill(db, sample, history):
    key,repo,step,anchor_path,query_sha = sample
    assert history[step][0] == query_sha
    catalog = {}
    incident = []
    for i, (sha, paths) in enumerate(history[:step]):
        if len(paths) > 64:
            paths = []
        for path in paths:
            if path not in catalog:
                catalog[path] = len(catalog)
        members = [catalog[path] for path in paths]
        if i >= step - 32:
            db.execute("INSERT INTO recent VALUES(?,?,?)",(key,i%32,encode_ids(members)))
        if anchor_path in paths:
            incident.append((i,sha,members))
    anchor = catalog[anchor_path]
    db.execute("INSERT INTO cases VALUES(?,?,?,?,?)",(key,repo,step,query_sha,anchor))
    db.executemany("INSERT INTO catalog VALUES(?,?,?)",[(key,f,p) for p,f in catalog.items()])
    values = {}
    refs = []
    occupancy = 0
    for age,(i,sha,members) in enumerate(reversed(incident[-8:])):
        db.execute("INSERT INTO event VALUES(?,?,?,?)",(key,i,sha,encode_ids(members)))
        if len(members) > 1:
            occupancy |= 1 << age
            refs.append(i)
        for f in members:
            if f != anchor:
                values[f] = values.get(f,0) | (128 >> age)
    db.execute("INSERT INTO posting VALUES(?,?,?)",(key,occupancy,encode_ids(refs)))
    db.execute("INSERT INTO masks VALUES(?,?)",(key,pack(values)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    with gzip.open(HERE.parent/"panel/events.json.gz","rt",encoding="utf-8") as file:
        corpus = json.load(file)
    with TemporaryDirectory(dir=HERE) as tmp:
        target = Path(tmp)/"examples.sqlite"
        with closing(sqlite3.connect(target)) as db:
            db.executescript(SCHEMA)
            with db:
                for sample in SAMPLES:
                    fill(db,sample,corpus[sample[1]])
            assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
        published = HERE/"examples.sqlite"
        if args.verify:
            assert target.read_bytes() == published.read_bytes(), "Snapshot differs."
        else:
            target.replace(published)
    print("OK: 3 observed pre-query SQLite snapshots")


if __name__=="__main__":
    main()
