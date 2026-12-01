"""Assemble the small read-only graph database from the frozen BugsJS inputs."""
import argparse
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sqlite3

HERE=Path(__file__).resolve().parent
ISSUE=HERE.parent/"issue_read"
OLD=HERE.parents[1]/"graph_memory_round64"/"external"

def read(path):
    data=path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)

SCHEMA="""
CREATE TABLE file(id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE);
CREATE TABLE task(id TEXT PRIMARY KEY, repo TEXT, issue INTEGER, base TEXT, observation TEXT, bytes INTEGER, prefix_hash TEXT) WITHOUT ROWID;
CREATE TABLE candidate(q TEXT, pos INTEGER, file INTEGER NOT NULL, PRIMARY KEY(q,pos)) WITHOUT ROWID;
CREATE TABLE dependency(q TEXT, ordinal INTEGER, file INTEGER NOT NULL, PRIMARY KEY(q,ordinal)) WITHOUT ROWID;
CREATE TABLE episode(id INTEGER PRIMARY KEY, sha TEXT NOT NULL UNIQUE);
CREATE TABLE slot(q TEXT, anchor INTEGER, age INTEGER, event INTEGER NOT NULL, PRIMARY KEY(q,anchor,age)) WITHOUT ROWID;
CREATE TABLE member(event INTEGER, file INTEGER, PRIMARY KEY(event,file)) WITHOUT ROWID;
CREATE TABLE target(q TEXT, file INTEGER, PRIMARY KEY(q,file)) WITHOUT ROWID;
CREATE TABLE source(label TEXT PRIMARY KEY, sha256 TEXT) WITHOUT ROWID;
"""

def build(output):
    files={"ranks":ISSUE/"ranks.json.gz","observations":ISSUE/"observations.json.gz","source":OLD/"article-source.json.gz",
           "registry":OLD/"inventory.json.gz","targets":OLD/"article-labels.json.gz","seal":ISSUE/"seal.json"}
    frozen=read(files["seal"])
    for k in ("ranks","observations","source","registry"):
        label=files[k].relative_to(HERE.parents[1]).as_posix()
        assert sha256(files[k].read_bytes()).hexdigest()==frozen["digest"][label]
    rows=read(files["ranks"]); observations=read(files["observations"])
    history=read(files["source"])["rows"]; registry=read(files["registry"])["selected"]
    gold=read(files["targets"])["rows"]
    assert rows.keys()==observations.keys()==gold.keys() and len(rows)==87
    used={};slotted=[]
    for q,r in rows.items():
        past={sha:paths for sha,n,paths in history[q]["past"] if 2<=n<=20}
        assert set(r["slots"])==set(r["imports"])
        for anchor,events in r["slots"].items():
            for age,event in enumerate(events):
                paths=tuple(sorted(past[event]))
                assert anchor in paths and used.setdefault(event,paths)==paths
                slotted.append((q,anchor,age,event))
    all_paths=sorted({p for r in rows.values() for p in r["native_paths"]}|{p for paths in used.values() for p in paths})
    fid={p:i for i,p in enumerate(all_paths,1)}
    eid={sha:i for i,sha in enumerate(sorted(used),1)}
    tmp=output.with_suffix(".building.sqlite")
    if tmp.exists():raise FileExistsError(tmp)
    db=sqlite3.connect(tmp)
    try:
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO source VALUES(?,?)",[(k,sha256(f.read_bytes()).hexdigest()) for k,f in files.items()])
        db.executemany("INSERT INTO file VALUES(?,?)",[(i,p) for p,i in fid.items()])
        db.executemany("INSERT INTO episode VALUES(?,?)",[(i,h) for h,i in eid.items()])
        db.executemany("INSERT INTO member VALUES(?,?)",[(eid[h],fid[p]) for h in sorted(used) for p in used[h]])
        db.executemany("INSERT INTO slot VALUES(?,?,?,?)",[(q,fid[a],s,eid[e]) for q,a,s,e in slotted])
        for q,r in sorted(rows.items()):
            o=observations[q];n=r["native_paths"]
            assert o["path"]==n[0] and o["imports"]==r["imports"] and o["base"]==r["base"]
            db.execute("INSERT INTO task VALUES(?,?,?,?,?,?,?)",(q,r["repo"],registry[q]["issue"],r["base"],o["status"],o["bytes"],o.get("sha256")))
            db.executemany("INSERT INTO candidate VALUES(?,?,?)",[(q,i,fid[p]) for i,p in enumerate(n,1)])
            db.executemany("INSERT INTO dependency VALUES(?,?,?)",[(q,i,fid[p]) for i,p in enumerate(r["imports"],1)])
            db.executemany("INSERT INTO target VALUES(?,?)",[(q,fid[p]) for p in gold[q]])
        db.commit()
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
        db.execute("VACUUM")
    finally:db.close()
    tmp.replace(output)
    print(output.name,output.stat().st_size,"bytes")

if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("--out",type=Path,default=HERE/"evidence.sqlite")
    build(args.parse_args().out)
