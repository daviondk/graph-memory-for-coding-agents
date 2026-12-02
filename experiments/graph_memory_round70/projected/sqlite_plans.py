"""SQLite implementations of the exact mask and mandatory-source contracts."""
import sqlite3
from time import perf_counter
from base import K,UNIT,classes,decode,encode,extensions,filtered,inventory,ordering

MODES=("normalized_archive","packed_archive","full_windows","projected_windows","mask_table")
META="SELECT stream, start, n FROM window WHERE id=?"
ROWS="""SELECT e.j,e.stamp,e.d,x.pos,x.p FROM event e JOIN edge x
        ON x.owner=e.owner AND x.j=e.j
        WHERE e.owner=? AND e.j>=? AND e.j<? ORDER BY e.j,x.pos"""
TOP="""SELECT x.p FROM event e JOIN edge x ON e.owner=x.owner AND e.j=x.j
        WHERE e.owner=? AND e.j>=? AND e.j<? AND ((? >> (e.j-?))&1) = 1
        GROUP BY x.p ORDER BY sum(?/e.d) DESC,max(32*e.j+31-x.pos) DESC LIMIT ?"""


def build(file,mode,bank,windows):
    start=perf_counter()
    # Precompute any derived inputs before timing SQLite insertion.
    prepared=[]
    stream_ids={sid:i for i,sid in enumerate(sorted(bank))}
    metas=[(wid,stream_ids[sid],lo,len(es)) for wid,sid,lo,es in windows]
    if mode.endswith("_archive"):
        for sid,seq in sorted(bank.items()):
            for j,(stamp,d,ps) in enumerate(seq):
                prepared.append((stream_ids[sid],j,stamp,d,list(enumerate(ps))))
    elif mode.endswith("_windows"):
        for wid,sid,lo,es in windows:
            data=filtered(es) if mode=="projected_windows" else es
            prepared.extend((wid,j,stamp,d,ps) for j,(stamp,d,ps) in enumerate(data))
    else:
        for wid,sid,lo,es in windows:
            prepared.extend((wid,m,encode(ordering(es,m))) for m in range(1<<len(es)))
    pre_ms=(perf_counter()-start)*1000
    start=perf_counter()
    db=sqlite3.connect(file)
    db.execute("PRAGMA page_size=4096")
    db.execute("PRAGMA journal_mode=DELETE")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE stream(id INTEGER PRIMARY KEY,name TEXT NOT NULL)")
    db.execute("CREATE TABLE window(id INTEGER PRIMARY KEY,stream INTEGER NOT NULL,start INTEGER NOT NULL,n INTEGER NOT NULL)")
    db.executemany("INSERT INTO stream VALUES(?,?)",[(n,sid) for sid,n in stream_ids.items()])
    db.executemany("INSERT INTO window VALUES(?,?,?,?)",metas)
    if mode=="mask_table":
        db.execute("CREATE TABLE answer(wid INTEGER,mask INTEGER,body BLOB,PRIMARY KEY(wid,mask)) WITHOUT ROWID")
        db.executemany("INSERT INTO answer VALUES(?,?,?)",prepared)
        counts=dict(answer_rows=len(prepared),blob_bytes=sum(len(r[-1]) for r in prepared))
    elif mode=="packed_archive":
        db.execute("CREATE TABLE packed(owner INTEGER,j INTEGER,stamp INTEGER,d INTEGER,body BLOB,PRIMARY KEY(owner,j)) WITHOUT ROWID")
        packed=[(o,j,t,d,encode(p for _,p in ps)) for o,j,t,d,ps in prepared]
        db.executemany("INSERT INTO packed VALUES(?,?,?,?,?)",packed)
        counts=dict(event_rows=len(packed),edge_memberships=sum(len(ps) for o,j,t,d,ps in prepared),blob_bytes=sum(len(r[-1]) for r in packed))
    else:
        db.execute("CREATE TABLE event(owner INTEGER,j INTEGER,stamp INTEGER,d INTEGER,PRIMARY KEY(owner,j)) WITHOUT ROWID")
        db.execute("CREATE TABLE edge(owner INTEGER,j INTEGER,pos INTEGER,p INTEGER NOT NULL,PRIMARY KEY(owner,j,pos)) WITHOUT ROWID")
        db.executemany("INSERT INTO event VALUES(?,?,?,?)",[r[:4] for r in prepared])
        edges=[(o,j,i,p) for o,j,t,d,ps in prepared for i,p in ps]
        db.executemany("INSERT INTO edge VALUES(?,?,?,?)",edges)
        counts=dict(event_rows=len(prepared),edge_rows=len(edges))
    db.commit()
    assert db.execute("PRAGMA quick_check").fetchone()==("ok",)
    db.close()
    return dict(prep_ms=pre_ms,sqlite_build_and_check_ms=(perf_counter()-start)*1000,bytes=file.stat().st_size,**counts)


class View:
    def __init__(self,file,mode,cold=None):
        self.db=sqlite3.connect(file.as_uri()+"?mode=ro",uri=True)
        self.db.execute("PRAGMA query_only=ON")
        self.db.execute("BEGIN")
        self.mode=mode
        self.cold=cold

    def close(self):
        self.db.close()

    def meta(self,wid):
        owner,lo,n=self.db.execute(META,(wid,)).fetchone()
        return (owner,lo,n) if self.mode.endswith("_archive") else (wid,0,n)

    def raw(self,wid,meta=None):
        owner,lo,n=meta if meta is not None else self.meta(wid)
        if self.mode=="packed_archive":
            return [(t,d,tuple(enumerate(decode(blob)))) for t,d,blob in self.db.execute(
                "SELECT stamp,d,body FROM packed WHERE owner=? AND j>=? AND j<? ORDER BY j",(owner,lo,lo+n))]
        assert self.mode!="mask_table"
        events=[]
        for j,t,d,i,p in self.db.execute(ROWS,(owner,lo,lo+n)):
            if j-lo==len(events):
                events.append((t,d,[]))
            events[j-lo][2].append((i,p))
        assert len(events)==n
        return events

    def top(self,wid,mask):
        owner,lo,n=self.meta(wid)
        if self.mode=="mask_table":
            return decode(self.db.execute("SELECT body FROM answer WHERE wid=? AND mask=?",(wid,mask)).fetchone()[0])
        if self.mode=="packed_archive":
            return ordering(self.raw(wid,(owner,lo,n)),mask)
        return tuple(v[0] for v in self.db.execute(TOP,(owner,lo,lo+n,mask,lo,UNIT,K)))

    def classify(self,wid,m):
        meta=self.meta(wid)
        if self.mode=="mask_table":
            known=inventory(self.cold.raw(wid))
            rows=(decode(x[0]) for x in self.db.execute("SELECT body FROM answer WHERE wid=? AND (mask & ?)=?",(wid,m,m)))
            return classes(rows,known,m)
        events=self.raw(wid,meta)
        original=self.cold.raw(wid) if self.mode=="projected_windows" else events
        return classes((ordering(events,s) for s in extensions(len(events),m)),inventory(original),m)
