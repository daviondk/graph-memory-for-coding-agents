"""Exact path-to-positive-partners implementations. The serving functions keep no result cache."""
from collections import Counter, defaultdict, deque
from contextlib import closing
from functools import lru_cache
import json
from pathlib import Path
import sqlite3
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"graph_memory_round64/serving/timing"))
import timing as prior

ARMS=("id","paths","stream","cards","hybrid")
SCHEMAS=("id","paths","cards","hybrid")
EDGE=("CREATE TABLE edge(anchor TEXT NOT NULL,partner TEXT NOT NULL,n INTEGER NOT NULL,"
      "PRIMARY KEY(anchor,partner)) WITHOUT ROWID")
CARDS="CREATE TABLE card(anchor TEXT PRIMARY KEY,payload BLOB) WITHOUT ROWID"


def graph(history):
    windows=defaultdict(lambda:deque(maxlen=8))
    for _,size,paths in reversed(history):
        if 2<=size<=20:
            assert len(paths)==len(set(paths))==size
            for anchor in paths:
                windows[anchor].append(paths)
    out={}
    for anchor,events in windows.items():
        neighbors=Counter(p for paths in events for p in paths if p!=anchor)
        out[anchor]=dict(sorted(neighbors.items()))
    return dict(sorted(out.items()))


def build(path,kind,adj,page_limit=None):
    edge_rows=card_rows=null_cards=blob_bytes=0
    start=time.perf_counter_ns()
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA page_size=4096")
        if page_limit is not None:
            assert db.execute("PRAGMA max_page_count="+str(page_limit)).fetchone()[0]==page_limit
        if kind=="id":
            db.execute("CREATE TABLE file(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL)")
            db.execute("CREATE TABLE edge(anchor INTEGER,partner INTEGER,n INTEGER NOT NULL,"
                       "PRIMARY KEY(anchor,partner)) WITHOUT ROWID")
            names={p:i for i,p in enumerate(adj)}
            db.executemany("INSERT INTO file VALUES(?,?)",((i,p) for p,i in names.items()))
            for a,items in adj.items():
                db.executemany("INSERT INTO edge VALUES(?,?,?)",((names[a],names[p],n) for p,n in items.items()))
                edge_rows+=len(items)
        else:
            if kind in ("paths","hybrid"):
                db.execute(EDGE)
            if kind in ("cards","hybrid"):
                db.execute(CARDS)
            for a,items in adj.items():
                blob=None
                if kind in ("cards","hybrid"):
                    if kind=="cards" or len(items)<=20:
                        candidate=json.dumps(items,ensure_ascii=False,separators=(",",":")).encode()
                        if kind=="cards" or len(candidate)<=2048:
                            blob=candidate
                    db.execute("INSERT INTO card VALUES(?,?)",(a,blob))
                    card_rows+=1
                    null_cards+=blob is None
                    blob_bytes+=len(blob) if blob else 0
                if kind=="paths" or (kind=="hybrid" and blob is None):
                    db.executemany("INSERT INTO edge VALUES(?,?,?)",((a,p,n) for p,n in items.items()))
                    edge_rows+=len(items)
        db.execute("ANALYZE")
        db.commit()
    elapsed=time.perf_counter_ns()-start
    return dict(build_ns=elapsed,bytes=path.stat().st_size,dict_rows=len(adj) if kind=="id" else 0,
                edge_rows=edge_rows,card_rows=card_rows,external_cards=null_cards,payload_bytes=blob_bytes)


@lru_cache(maxsize=None)
def qmarks(n):
    return ",".join("?" for _ in range(n))


@lru_cache(maxsize=None)
def restrict_sql(na,nc):
    partner="partner IN ("+qmarks(nc)+")"
    if na==1:
        return "SELECT partner,n FROM edge WHERE anchor=? AND "+partner
    return ("SELECT partner,sum(n) FROM edge WHERE anchor IN ("+qmarks(na)+") AND "+partner+" GROUP BY partner")


@lru_cache(maxsize=None)
def anchored(what,na):
    fields,table={"stream":("partner,n","edge"),"cards":("payload","card"),"hybrid":("anchor,payload","card")}[what]
    return "SELECT "+fields+" FROM "+table+" WHERE anchor IN ("+qmarks(na)+")"


def fold(objects,candidates):
    result={}
    wanted=set(candidates)
    for blob in objects:
        neighbors=json.loads(blob)
        if len(neighbors)<=len(wanted):
            for path,weight in neighbors.items():
                if path in wanted:
                    result[path]=result.get(path,0)+weight
        else:
            for path in wanted:
                n=neighbors.get(path,0)
                if n:
                    result[path]=result.get(path,0)+n
    return result


def implementation(arm,db):
    run=db.execute
    if arm=="id":
        return prior.api("bind",db)
    if arm=="paths":
        def paths(a,c):
            if not (a and c): return {}
            return dict(run(restrict_sql(len(a),len(c)),tuple(a)+tuple(c)).fetchall())
        return paths
    if arm=="stream":
        def stream(a,c):
            if not (a and c): return {}
            rows=run(anchored("stream",len(a)),a).fetchall()
            if not rows: return {}
            found={}
            wanted=set(c)
            for p,n in rows:
                if p in wanted:
                    found[p]=found.get(p,0)+n
            return found
        return stream
    if arm=="cards":
        def cards(a,c):
            if not (a and c): return {}
            rows=run(anchored("cards",len(a)),a).fetchall()
            return fold((r[0] for r in rows),c) if rows else {}
        return cards
    assert arm=="hybrid"
    def hybrid(a,c):
        if not (a and c): return {}
        rows=run(anchored("hybrid",len(a)),a).fetchall()
        if not rows: return {}
        blobs=[]
        large=[]
        for anchor,blob in rows:
            if blob is None: large.append(anchor)
            else: blobs.append(blob)
        found=fold(blobs,c) if blobs else {}
        if large:
            more=run(restrict_sql(len(large),len(c)),tuple(large)+tuple(c)).fetchall()
            for p,n in more:
                found[p]=found.get(p,0)+n
        return found
    return hybrid


class Counted:
    """Materialize and charge wrapped queries for an untimed verification pass."""
    def __init__(self,db):
        self.db=db
        self.calls=self.rows=self.blob_bytes=0

    def execute(self,sql,args):
        values=self.db.execute(sql,args).fetchall()
        self.calls+=1
        self.rows+=len(values)
        self.blob_bytes+=sum(len(cell) for r in values for cell in r if isinstance(cell,bytes))
        class Result:
            def fetchall(self):
                return values
        return Result()
