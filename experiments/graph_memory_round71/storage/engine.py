"""SQLite layouts for retrieval under group withdrawals. Query code only reads the DB."""
import bisect
import gzip
import json
import math
import sqlite3
from pathlib import Path
from time import perf_counter_ns

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
STREAMS=EXP/"graph_memory_round70/focus/streams.json.gz"
GROUPS=HERE.parent/"groups/per-window.json.gz"
PANELS=("lite","swe_agent")
LAYOUTS=("raw","window","shared")
PLANS=("raw_replay","python_group","sql_group","window","shared")
STRIDE=1<<16
SCHEMA="""
CREATE TABLE session(sid INTEGER PRIMARY KEY, panel TEXT, original TEXT, repo TEXT, task TEXT, scale INTEGER);
CREATE TABLE observed_read(sid INTEGER,j INTEGER,start INTEGER,stop INTEGER,file INTEGER,kind TEXT,
 PRIMARY KEY(sid,j)) WITHOUT ROWID;
CREATE TABLE event(sid INTEGER,j INTEGER,t INTEGER,width INTEGER,w INTEGER,PRIMARY KEY(sid,j)) WITHOUT ROWID;
CREATE TABLE edge(sid INTEGER,j INTEGER,pos INTEGER,file INTEGER,PRIMARY KEY(sid,j,pos)) WITHOUT ROWID;
CREATE TABLE win(wid INTEGER PRIMARY KEY,sid INTEGER,lo INTEGER,hi INTEGER);
CREATE TABLE block(wid INTEGER,g INTEGER,sid INTEGER,lo INTEGER,hi INTEGER,PRIMARY KEY(wid,g)) WITHOUT ROWID;
"""
RAW="""SELECT e.j,e.pos,e.file,s.w FROM event s JOIN edge e ON e.sid=s.sid AND e.j=s.j
 WHERE s.sid=? AND s.j BETWEEN ? AND ? ORDER BY s.j,e.pos"""
# step and position form a unique tie key within one history, larger ranks first.
MERGE=f"""SELECT b.g,e.file,SUM(s.w),MAX(s.j*{STRIDE}-e.pos)
 FROM block b JOIN event s ON s.sid=b.sid AND s.j BETWEEN b.lo AND b.hi
 JOIN edge e ON e.sid=s.sid AND e.j=s.j WHERE b.wid=? GROUP BY b.g,e.file"""
WIN="""SELECT g,file,vote,tie FROM vote_window WHERE wid=?"""
SHARED="""SELECT b.g,f.file,f.vote,f.tie FROM block b JOIN vote_shared f
 ON f.sid=b.sid AND f.lo=b.lo AND f.hi=b.hi WHERE b.wid=?"""


def unpack(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def data(streams):
    tables={k:[] for k in ("session","observed_read","event","edge","win","block")}
    windows={}
    skipped=[]
    for panel in PANELS:
        for original, trace in sorted(streams[panel].items()):
            source=trace["ss"]
            if not source:
                continue
            widths=[len(files) for _,files in source]
            assert min(widths)>0 and max(widths)<STRIDE
            scale=math.lcm(*widths)
            if scale*len(widths)>=1<<63:
                skipped.append((panel,original))
                continue
            sid=len(tables["session"])+1
            tables["session"].append((sid,panel,original,trace["repo"],trace["unit"],scale))
            ends=sorted(r[1] for r in trace["rs"])
            tables["observed_read"].extend((sid,j,*r) for j,r in enumerate(trace["rs"]))
            groups=[bisect.bisect_left(ends,t) for t,_ in source]
            for j,(t,files) in enumerate(source):
                assert len(set(files))==len(files)
                tables["event"].append((sid,j,t,len(files),scale//len(files)))
                tables["edge"].extend((sid,j,pos,p) for pos,p in enumerate(files))
                lo=max(0,j-15)
                wid=len(windows)+1
                tables["win"].append((wid,sid,lo,j))
                starts=[lo]+[k for k in range(lo+1,j+1) if groups[k]!=groups[k-1]]
                bounds=list(zip(starts,starts[1:]+[j+1]))
                tables["block"].extend((wid,g,sid,a,b-1) for g,(a,b) in enumerate(bounds))
                windows[wid]=(panel,original,j+1,source[lo:j+1],[(a-lo,b-lo) for a,b in bounds])
    return tables,windows,skipped


def connect(path):
    db=sqlite3.connect(path)
    db.execute("PRAGMA page_size=4096")
    db.execute("PRAGMA journal_mode=DELETE")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA cache_size=-4096")
    db.execute("PRAGMA temp_store=MEMORY")
    return db


def build(path, layout, tables):
    start=perf_counter_ns()
    db=connect(path)
    db.executescript(SCHEMA)
    for name,rows in tables.items():
        marks=",".join("?" for _ in rows[0])
        db.executemany(f"INSERT INTO {name} VALUES ({marks})",rows)
    db.commit()
    base=perf_counter_ns()
    if layout=="window":
        db.execute("""CREATE TABLE vote_window(wid INTEGER,g INTEGER,file INTEGER,vote INTEGER,tie INTEGER,
         PRIMARY KEY(wid,g,file)) WITHOUT ROWID""")
        db.execute(f"""INSERT INTO vote_window SELECT b.wid,b.g,e.file,SUM(s.w),MAX(s.j*{STRIDE}-e.pos)
         FROM block b JOIN event s ON s.sid=b.sid AND s.j BETWEEN b.lo AND b.hi
         JOIN edge e ON e.sid=s.sid AND e.j=s.j GROUP BY b.wid,b.g,e.file""")
    elif layout=="shared":
        db.execute("""CREATE TABLE vote_shared(sid INTEGER,lo INTEGER,hi INTEGER,file INTEGER,vote INTEGER,tie INTEGER,
         PRIMARY KEY(sid,lo,hi,file)) WITHOUT ROWID""")
        db.execute(f"""INSERT INTO vote_shared SELECT b.sid,b.lo,b.hi,e.file,SUM(s.w),MAX(s.j*{STRIDE}-e.pos)
         FROM (SELECT DISTINCT sid,lo,hi FROM block) b JOIN event s ON s.sid=b.sid AND s.j BETWEEN b.lo AND b.hi
         JOIN edge e ON e.sid=s.sid AND e.j=s.j GROUP BY b.sid,b.lo,b.hi,e.file""")
    db.commit()
    db.close()
    finish=perf_counter_ns()
    return dict(base_ns=base-start,derived_and_close_ns=finish-base,total_ns=finish-start)


def interval_rows(db,wid):
    boundaries=db.execute("SELECT sid,lo,hi FROM block WHERE wid=? ORDER BY g",(wid,)).fetchall()
    sid=boundaries[0][0]
    return boundaries, db.execute(RAW,(sid,boundaries[0][1],boundaries[-1][2])).fetchall()


def load_rows(db,plan,wid):
    if plan in ("raw_replay","python_group"):
        bounds,raw=interval_rows(db,wid)
        starts=[r[1] for r in bounds]
        groups=[[] for _ in bounds]
        for j,pos,file,w in raw:
            groups[bisect.bisect_right(starts,j)-1].append((file,w,j*STRIDE-pos))
        if plan=="python_group":
            for g,edges in enumerate(groups):
                groups[g]=[(p,*v) for p,v in combine(edges).items()]
    else:
        query={"sql_group":MERGE,"window":WIN,"shared":SHARED}[plan]
        rows=db.execute(query,(wid,)).fetchall()
        groups=[[] for _ in range(1+max(r[0] for r in rows))]
        for g,file,w,tie in rows:
            groups[g].append((file,w,tie))
    return groups


def combine(edges):
    totals={}
    for file,w,tie in edges:
        if file in totals:
            old=totals[file]
            old[0]+=w
            old[1]=max(old[1],tie)
        else:
            totals[file]=[w,tie]
    return totals


def ordering(groups,mask):
    if not mask:
        return ()
    active=(edges for g,edges in enumerate(groups) if mask>>g&1)
    totals=combine(edge for edges in active for edge in edges)
    return tuple(sorted(totals,key=lambda p:(-totals[p][0],-totals[p][1])))


def audit_bounds(groups):
    # Iterate masks in numeric order. Conditional ranks only exist if the item is present.
    anchor=1<<(len(groups)-1)
    out={}
    present_at_min=set()
    for mask in range(anchor,anchor*2):
        order=ordering(groups,mask)
        if mask==anchor:
            present_at_min=set(order)
        for pos,file in enumerate(order,1):
            if file not in out:
                out[file]=[pos,pos,file not in present_at_min,mask,mask]
            else:
                item=out[file]
                if pos<item[0]:
                    item[0],item[3]=pos,mask
                if pos>item[1]:
                    item[1],item[4]=pos,mask
    return out


def selected(wid,n):
    anchor=1<<(n-1)
    return anchor|((wid*2654435761)&(anchor-1))


def query(db,plan,wid,kind):
    groups=load_rows(db,plan,wid)
    if kind=="bounds":
        return audit_bounds(groups)
    return ordering(groups,selected(wid,len(groups)))
