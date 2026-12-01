"""Version two observed evidence streams for point-in-time queries."""
from pathlib import Path
import sqlite3
import struct
from time import perf_counter_ns

MODES=("snapshots","whole","channels")
COLUMNS="traj INTEGER, step INTEGER, source INTEGER, pool INTEGER, keep INTEGER, search BLOB, imports BLOB"
KEY="PRIMARY KEY(traj,step)) WITHOUT ROWID"


def blob(values):
    return struct.pack(f"<{len(values)}I",*values)


def decode(payload):
    return struct.unpack(f"<{len(payload)//4}I",payload)


def versions(observations,mode):
    for traj,rows in enumerate(observations):
        prev_state=prev_window=prev_search=None
        for step,source,pool,keep,search,imports in rows:
            state=(source,pool,keep,search,imports)
            window=(source,pool,keep,imports)
            current=(source,search)
            if mode=="channels":
                if window!=prev_window:
                    yield "w",(traj,step,source,pool,keep,blob(imports))
                if current!=prev_search:
                    yield "s",(traj,step,source,blob(search))
            elif mode=="snapshots" or state!=prev_state:
                yield "v",(traj,step,source,pool,keep,blob(search),blob(imports))
            prev_state,prev_window,prev_search=state,window,current


def build(path,observations,mode):
    start=perf_counter_ns()
    db=sqlite3.connect(path)
    db.execute("PRAGMA page_size=4096")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA journal_mode=DELETE")
    db.execute("BEGIN")
    if mode=="channels":
        db.execute(f"CREATE TABLE w(traj INTEGER,step INTEGER,source INTEGER,pool INTEGER,keep INTEGER,imports BLOB,{KEY}")
        db.execute(f"CREATE TABLE s(traj INTEGER,step INTEGER,source INTEGER,search BLOB,{KEY}")
    else:
        db.execute(f"CREATE TABLE v({COLUMNS},{KEY}")
    statements={"s":"INSERT INTO s VALUES(?,?,?,?)","w":"INSERT INTO w VALUES(?,?,?,?,?,?)",
                "v":"INSERT INTO v VALUES(?,?,?,?,?,?,?)"}
    for table,values in versions(observations,mode):
        db.execute(statements[table],values)
    db.commit()
    elapsed=(perf_counter_ns()-start)/1e6
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db,elapsed


def restore(db,mode,addresses):
    output=[]
    key=" WHERE traj=? AND step<=? ORDER BY step DESC LIMIT 1"
    one="SELECT source,pool,keep,search,imports FROM v"+key
    window="SELECT source,pool,keep,imports FROM w"+key
    search="SELECT source,search FROM s"+key
    for coord in addresses:
        if mode=="channels":
            src,n,h,a=db.execute(window,coord).fetchone()
            version,b=db.execute(search,coord).fetchone()
            assert version==src
        else:
            src,n,h,b,a=db.execute(one,coord).fetchone()
        output.append((src,n,h,decode(b),decode(a)))
    return output
