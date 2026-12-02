"""Independent SQLite files over full named sessions. Common query implementation for every codec."""
import gzip
from math import lcm
import sqlite3
import sys
from pathlib import Path
from roster import CODEC, HERE, h, read

sys.path.insert(0,str(CODEC))
import encode as ordered
import binary as varint

PLANS=("varint_raw","varint_exact","ordered_raw","ordered_exact")
QUERY="SELECT record FROM memory WHERE session=?"
SCHEMA="CREATE TABLE memory(session TEXT PRIMARY KEY, record BLOB NOT NULL) WITHOUT ROWID"


def frames():
    archived=gzip.decompress((CODEC/"records.bin.gz").read_bytes())
    original={};known={}
    for x in read("frames.json.gz",CODEC):
        if x["scope"]!="session":continue
        key=x["run"]+"/"+x["session"]
        known[key]={}
        for c in ("ordered_raw","ordered_exact"):
            a,n=x["frames"][c];known[key][c]=archived[a:a+n]
        original[key]=ordered.decode(known[key]["ordered_raw"])
    return original,known


def encode(plan,rows):
    if plan=="varint_raw":return varint.encode(rows,"raw")[0]
    if plan.endswith("_exact"):
        _,pool=ordered.fields(rows)
    else:
        pool={p for _,ids in rows for p in ids}
    if plan.startswith("ordered"):return ordered.encode(rows,pool)[0]
    if plan.endswith("_exact"):rows=[(n,[p for p in ids if p in pool]) for n,ids in rows]
    return varint.encode(rows,"raw")[0]


def build(filename,plan,original):
    db=sqlite3.connect(filename)
    try:
        db.execute("PRAGMA page_size=4096");db.execute("PRAGMA journal_mode=DELETE");db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN");db.execute(SCHEMA)
        db.executemany("INSERT INTO memory VALUES (?,?)",((key,encode(plan,rows)) for key,rows in original.items()));db.commit()
    finally:db.close()


def connect(filename):
    db=sqlite3.connect(filename.resolve().as_uri()+"?mode=ro",uri=True)
    db.execute("PRAGMA query_only=ON");db.execute("PRAGMA cache_size=-512");db.execute("BEGIN")
    db.execute("SELECT COUNT(*) FROM memory").fetchone()
    assert db.in_transaction
    return db


def unpack(plan,blob):
    if plan.startswith("ordered"):
        rows=ordered.decode(blob)
        factor=lcm(*(d for d,_ in rows))
        return [(1<<i,factor//d,ids) for i,(d,ids) in reversed(list(enumerate(rows)))]
    recovered=varint.decode(blob)
    return [(1<<i,recovered["weights"][i],recovered["rows"][i]) for i in reversed(range(len(recovered["widths"]))) ]


def lookup(db,plan,key):return unpack(plan,db.execute(QUERY,(key,)).fetchone()[0])


def leading(packed,mask,k):
    total={}
    for bit,weight,ids in packed:
        if bit&mask:
            for p in ids:total[p]=total.get(p,0)+weight
    return sorted(total,key=total.get,reverse=True)[:k]


def answer(rows,mask,contract):
    if contract=="top":return leading(rows,mask,3)
    latest=1<<(len(rows)-1);observed=set()
    for live in range(latest,2*latest):
        pair=leading(rows,live,2)
        if len(pair)==2:observed.add(pair[1])
    return sorted(observed)


def truth(rows,mask):
    # Independent reference, earliest-to-latest update of source and stored position.
    scale=lcm(*(d for d,_ in rows))
    def one(mask):
        rec={}
        for i,(d,ids) in enumerate(rows):
            if mask>>i&1:
                for pos,p in enumerate(ids):
                    prev=rec.get(p)
                    rec[p]=((prev[0] if prev else 0)+scale//d,i,-pos)
        return sorted(rec,key=rec.get,reverse=True)
    latest=1<<(len(rows)-1);second=set()
    for s in range(latest,latest*2):
        ranked=one(s)
        if len(ranked)>1:second.add(ranked[1])
    return dict(top=one(mask)[:3],second=sorted(second))
