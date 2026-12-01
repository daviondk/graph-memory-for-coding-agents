"""Build the portable SQLite database from frozen pre-label Git slots and release metadata."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sqlite3
import tempfile
from contextlib import closing
import argparse

HERE = Path(__file__).resolve().parent
R63 = HERE.parents[1] / "graph_memory_round63"


def read(file):
    return json.loads(gzip.decompress(file.read_bytes()))


def build(path):
    examples=read(R63/"codenib"/"inputs.json.gz")
    # Ground truth is stored in separate tables, queried only in evaluation mode.
    labels=read(R63/"codenib"/"source_audit"/"canonical.json.gz")
    history={}
    for file in (R63.parent/"graph_memory_round55"/"benchmark_history"/"history.json.gz",
                 R63.parent/"graph_memory_round56"/"code2test"/"histories.json.gz",
                 R63/"dense_transfer"/"extra-history.json.gz"):
        history.update(read(file))
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA page_size=4096")
        db.executescript("""
        CREATE TABLE task(q TEXT PRIMARY KEY,repo TEXT,base TEXT,kind TEXT) WITHOUT ROWID;
        CREATE TABLE anchor(q TEXT,i INTEGER,path TEXT,PRIMARY KEY(q,i)) WITHOUT ROWID;
        CREATE TABLE candidate(q TEXT,i INTEGER,path TEXT,PRIMARY KEY(q,i)) WITHOUT ROWID;
        CREATE TABLE slot(q TEXT,a INTEGER,age INTEGER,sha TEXT,size INTEGER,PRIMARY KEY(q,a,age)) WITHOUT ROWID;
        CREATE TABLE member(sha TEXT,path TEXT,PRIMARY KEY(sha,path)) WITHOUT ROWID;
        CREATE TABLE gold(q TEXT,i INTEGER,PRIMARY KEY(q,i)) WITHOUT ROWID;
        CREATE TABLE denominator(q TEXT PRIMARY KEY,n INTEGER) WITHOUT ROWID;
        """)
        populated=set()
        for q,row in sorted(examples.items()):
            db.execute("INSERT INTO task VALUES(?,?,?,?)",(q,row["repo"],row["base"],row["kind"]))
            db.executemany("INSERT INTO candidate VALUES(?,?,?)",[(q,i,p) for i,p in enumerate(row["paths"])])
            db.executemany("INSERT INTO anchor VALUES(?,?,?)",[(q,i,p) for i,p in enumerate(row["anchors"])])
            source={rev:members for rev,n,members in history.get(row["base"],{}).get("history",[]) if 2<=n<=20}
            for a,slots in enumerate(row["events"]):
                for age,(rev,n,indices) in enumerate(slots):
                    members=source[rev]
                    assert row["anchors"][a] in members and len(members)==n
                    assert indices==[i for i,p in enumerate(row["paths"]) if p in members and p not in row["anchors"]]
                    db.execute("INSERT INTO slot VALUES(?,?,?,?,?)",(q,a,age,rev,n))
                    if rev not in populated:
                        db.executemany("INSERT INTO member VALUES(?,?)",[(rev,p) for p in members])
                        populated.add(rev)
            gold=set(labels[q]["gold_files"])
            db.execute("INSERT INTO denominator VALUES(?,?)",(q,len(gold)))
            db.executemany("INSERT INTO gold VALUES(?,?)",[(q,i) for i,p in enumerate(row["paths"]) if p in gold])
        db.commit()
        return {name:db.execute("SELECT COUNT(*) FROM "+name).fetchone()[0] for name in
                ("task","anchor","candidate","slot","member","gold","denominator")}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        path=Path(tmp)/"evidence.sqlite"
        print(build(path))
        data=path.read_bytes()
    target=HERE/"evidence.sqlite"
    if args.verify:
        assert data==target.read_bytes()
    else:
        target.write_bytes(data)
