"""Normalize observed file-search incidences in SQLite and replay an admissible source mask."""
from fractions import Fraction
from math import lcm
from pathlib import Path
import sqlite3
import sys

HERE=Path(__file__).resolve().parent
POSITION=HERE.parent/"position"
sys.path.insert(0,str(POSITION))
from panel import windows,policies
from reach import Index,decide

EXAMPLES=[
    dict(label="An independent withdrawal",run="2",session="02d50d62d9c04c839e5d",stop=3,mode="independent",file="1"),
    dict(label="A grouped withdrawal",run="3",session="0c0c9303ff9033d80f4b",stop=4,mode="grouped",file="4339409859939438"),
]

SCHEMA="""
PRAGMA foreign_keys=ON;
CREATE TABLE session(id INTEGER PRIMARY KEY, run TEXT NOT NULL, token TEXT NOT NULL, task TEXT NOT NULL, UNIQUE(run,token));
CREATE TABLE observation(session INTEGER REFERENCES session(id), seq INTEGER, width INTEGER NOT NULL CHECK(width>0), PRIMARY KEY(session,seq)) WITHOUT ROWID;
CREATE TABLE file(session INTEGER REFERENCES session(id), raw INTEGER NOT NULL, alias INTEGER NOT NULL, PRIMARY KEY(session,raw), UNIQUE(session,alias)) WITHOUT ROWID;
CREATE TABLE mention(session INTEGER NOT NULL, seq INTEGER NOT NULL, pos INTEGER NOT NULL, raw INTEGER NOT NULL,
  PRIMARY KEY(session,seq,pos), UNIQUE(session,seq,raw),
  FOREIGN KEY(session,seq) REFERENCES observation(session,seq), FOREIGN KEY(session,raw) REFERENCES file(session,raw)) WITHOUT ROWID;
CREATE INDEX file_support ON mention(session,raw,seq,pos);
CREATE TABLE window(session INTEGER NOT NULL, stop INTEGER NOT NULL, start INTEGER NOT NULL,
  PRIMARY KEY(session,stop), FOREIGN KEY(session,stop) REFERENCES observation(session,seq)) WITHOUT ROWID;
CREATE TABLE source_group(session INTEGER NOT NULL, stop INTEGER NOT NULL, mode TEXT NOT NULL, ordinal INTEGER NOT NULL, mask INTEGER NOT NULL,
  PRIMARY KEY(session,stop,mode,ordinal), FOREIGN KEY(session,stop) REFERENCES window(session,stop)) WITHOUT ROWID;
PRAGMA user_version=1;
"""


def create(path):
    if path.exists():
        raise FileExistsError("Choose a new SQLite filename")
    with sqlite3.connect(path) as db:
        db.executescript(SCHEMA)
        sids={}; last_seq={}; aliases={}
        for w in windows():
            key=(w["run"],w["session"])
            if key not in sids:
                sid=db.execute("INSERT INTO session(run,token,task) VALUES (?,?,?)",(*key,w["task"])).lastrowid
                sids[key]=sid; last_seq[sid]=0; aliases[sid]={}
            sid=sids[key]
            end=w["stop"]; events=w["events"]; start=end-len(events)+1
            assert end==last_seq[sid]+1
            width,files=events[-1]; last_seq[sid]=end
            db.execute("INSERT INTO observation VALUES(?,?,?)",(sid,end,width))
            for pos,f in enumerate(files):
                if f not in aliases[sid]:
                    aliases[sid][f]=len(aliases[sid])+1
                    db.execute("INSERT INTO file VALUES(?,?,?)",(sid,f,aliases[sid][f]))
                db.execute("INSERT INTO mention VALUES(?,?,?,?)",(sid,end,pos,f))
            db.execute("INSERT INTO window VALUES(?,?,?)",(sid,end,start))
            for mode,fixed,groups in policies(w):
                db.executemany("INSERT INTO source_group VALUES(?,?,?,?,?)",[(sid,end,mode,k,m) for k,m in enumerate([fixed,*groups])])
        assert db.execute("PRAGMA foreign_key_check").fetchall()==[]
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
    db.close()


def open_read(path):
    db=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)
    db.row_factory=sqlite3.Row
    if db.execute("PRAGMA user_version").fetchone()[0]!=1:
        db.close();raise ValueError("Unsupported database schema")
    return db


def catalog(db):
    sessions=db.execute("SELECT id,run,token,task,max(stop) AS stops FROM session JOIN window ON id=session GROUP BY id ORDER BY run,token")
    result=[dict(r) for r in sessions]
    sample=[dict(ex,sid=next(v["id"] for v in result if (v["run"],v["token"])==(ex["run"],ex["session"]))) for ex in EXAMPLES]
    stats={t:db.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in ("session","observation","mention","window","source_group")}
    return dict(sessions=result,stats=stats,examples=sample)


def get_window(db,sid,end,mode):
    row=db.execute("SELECT start,run,token,task FROM window JOIN session ON session.id=window.session WHERE session.id=? AND stop=?",(sid,end)).fetchone()
    if row is None:
        raise LookupError("Unknown session or window")
    masks=[v[0] for v in db.execute("SELECT mask FROM source_group WHERE session=? AND stop=? AND mode=? ORDER BY ordinal",(sid,end,mode))]
    if not masks:
        raise ValueError("Unavailable withdrawal mode for this run")
    start=row["start"]
    events=[dict(seq=s,width=d,files=[]) for s,d in db.execute("SELECT seq,width FROM observation WHERE session=? AND seq BETWEEN ? AND ? ORDER BY seq",(sid,start,end))]
    names={}
    for seq,pos,raw,alias in db.execute("""
      SELECT m.seq,m.pos,m.raw,f.alias FROM mention m JOIN file f ON f.session=m.session AND f.raw=m.raw
      WHERE m.session=? AND m.seq BETWEEN ? AND ? ORDER BY m.seq,m.pos""",(sid,start,end)):
        assert pos==len(events[seq-start]["files"])
        events[seq-start]["files"].append(str(raw)); names[str(raw)]=alias
    return dict(sid=sid,run=row["run"],session=row["token"],task=row["task"],stop=end,start=start,mode=mode,
                masks=masks,full=(1<<len(events))-1,events=events,names=names,worlds=1<<(len(masks)-1))


RANK_SQL="""
WITH votes AS (
 SELECT m.raw,f.alias,sum(?1 / o.width) AS score,max((o.seq-?2+1)*?3-m.pos) AS tag
 FROM mention m JOIN observation o ON m.session=o.session AND m.seq=o.seq
 JOIN file f ON f.session=m.session AND f.raw=m.raw
 WHERE m.session=?4 AND m.seq BETWEEN ?2 AND ?5 AND (?6 & (1 << (m.seq-?2)))<>0
 GROUP BY m.raw
)
SELECT raw,alias,score,tag,row_number() OVER (ORDER BY score DESC,tag DESC) AS place FROM votes ORDER BY place
"""


def ranking(db,w,mask):
    if mask<0 or mask>w["full"] or mask&w["masks"][0]!=w["masks"][0] or any(mask&g not in (0,g) for g in w["masks"]):
        raise ValueError("Invalid mask: keep the pinned sources and toggle optional groups as whole units")
    unit=lcm(*(e["width"] for e in w["events"]))
    stride=max(len(e["files"]) for e in w["events"])+1
    rows=db.execute(RANK_SQL,(unit,w["start"],stride,w["sid"],w["stop"],mask))
    return [dict(file=str(r["raw"]),alias=r["alias"],rank=r["place"],score=str(Fraction(r["score"],unit))) for r in rows]


def solve(db,w,name,mask):
    raw=int(name)
    if raw<0 or raw>=2**63:
        raise ValueError("File ID is outside the supported numeric range")
    name=str(raw)
    active=ranking(db,w,mask); full=active if mask==w["full"] else ranking(db,w,w["full"])
    old={r["file"]:r["rank"] for r in full}
    for r in active:r["full_rank"]=old[r["file"]]
    position=lambda rows:next((r["rank"] for r in rows if r["file"]==name),None)
    events=[(e["width"],list(map(int,e["files"]))) for e in w["events"]]
    idx=Index(events,w["masks"][0],w["masks"][1:])
    witness,counters=decide(idx,raw,"forced") if raw in idx.ids else (None,{})
    witness_ranks=ranking(db,w,witness) if witness is not None else []
    assert witness is None or position(witness_ranks)==2
    supports=[dict(seq=r["seq"],position=r["pos"]+1,active=bool(mask&(1<<(r["seq"]-w["start"]))))
              for r in db.execute("SELECT seq,pos FROM mention WHERE session=? AND raw=? AND seq BETWEEN ? AND ? ORDER BY seq",
                                  (w["sid"],raw,w["start"],w["stop"]))]
    current={r["file"] for r in active}
    return dict(mask=mask,file=name,known=raw in idx.ids,alias=w["names"].get(name),rank=position(active),full_rank=position(full),
                witness=witness,witness_ranking=witness_ranks[:3],counters=dict(counters),support=supports,ranking=active,
                absent_files=[f for f in old if f not in current])
