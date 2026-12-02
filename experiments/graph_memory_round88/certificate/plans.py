"""Exact top-k file ranking with an event-invalidated score index."""
from contextlib import closing
import heapq
from math import inf, log1p
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
R87 = HERE.parents[1] / "graph_memory_round87"
sys.path.insert(0,str(R87/"demo"))
import engine

WEIGHTS = tuple(engine.corpus()["weights"][name] for name in engine.FEATURES)
assert WEIGHTS[0]>=0 and WEIGHTS[1]>=0 and WEIGHTS[2]<=0 and WEIGHTS[7]>=0 and WEIGHTS[9]>=0
PARAMS = {f"w{i}":w for i,w in enumerate(WEIGHTS)}
FULL = (engine.QUERY % (engine.EXPR,"score DESC, sr")).replace("SELECT *, :w0","SELECT file,sr, :w0")
BASE_INDEX = """
CREATE INDEX file_order ON files(last_search DESC,position);
CREATE INDEX read_order ON reads(last_start DESC);
"""
BOUND_INDEX = """
CREATE TABLE bounds(file INTEGER PRIMARY KEY, ceiling REAL NOT NULL);
CREATE INDEX largest ON bounds(ceiling DESC,file);
"""
INVALIDATE = """
INSERT INTO bounds(file,ceiling) SELECT file,? FROM files WHERE file=?
ON CONFLICT(file) DO UPDATE SET ceiling=excluded.ceiling
"""
POINT = """
SELECT f.file,f.last_search,f.position,f.best,f.width,f.count,coalesce(r.count,0),
       1 + (SELECT count(*) FROM files WHERE last_search>f.last_search) +
           (SELECT count(*) FROM files WHERE last_search=f.last_search AND position<f.position) AS sr,
       CASE WHEN r.file IS NULL THEN 0
            ELSE 1 + (SELECT count(*) FROM reads WHERE last_start>r.last_start) END AS rr
FROM files f LEFT JOIN reads r USING(file) WHERE f.file=?
"""


def value(parts,age,read_rank):
    pos,best,width,repeats,opens,srank=parts
    features=(age==0,1/(1+age),log1p(age),log1p(repeats),1/pos,1/best,
              1/width,1/srank,log1p(opens),1/read_rank if read_rank else 0.)
    # SQLite's published expression is a left-to-right sequence of binary additions.
    total=0.
    for term,w in zip(features,WEIGHTS):
        total += term*w
    return total


class Plan:
    def __init__(self, mode):
        if mode not in {"Full","Last","Next","Touch"}:
            raise ValueError(mode)
        self.mode=mode
        self.db=sqlite3.connect(":memory:")
        self.db.execute("PRAGMA page_size=1024")
        self.db.create_function("ln1p",1,log1p,deterministic=True)
        self.db.executescript(engine.SCHEMA+BASE_INDEX)
        if mode in ("Next","Last"):
            self.db.executescript(BOUND_INDEX)
        self.cached=None
        self.previous=()
        self.dirty=set()
        self.step=-1

    def ingest(self, step, row, reads):
        assert step==self.step+1
        self.step=step
        self.cached=None
        engine.ingest(self.db,step,row,reads)
        if self.mode!="Full":
            self.dirty=set(row) | {f for f,_ in reads}
        if self.mode in ("Next","Last"):
            self.db.executemany(INVALIDATE,((inf,f) for f in sorted(self.dirty)))

    def point(self,file):
        row=self.db.execute(POINT,(file,)).fetchone()
        if row is None:
            return None
        _,last,pos,best,width,repeats,opens,srank,rr=row
        parts=(pos,best,width,repeats,opens,srank)
        age=self.step-last
        score=value(parts,age,rr)
        next_bound=value(parts,age+1,rr) if self.mode=="Next" else score
        return score,-srank,file,next_bound

    def top(self):
        if self.cached is not None:
            return self.cached,0,0
        answer,evaluations,entries=self._compute()
        self.cached=answer
        return answer,evaluations,entries

    def _compute(self):
        if self.mode=="Full":
            rows=self.db.execute(FULL,dict(PARAMS,step=self.step))
            return tuple(f for f,sr,score in rows),0,0
        if self.mode=="Touch":
            candidates=set(self.previous) | self.dirty
            points=[p for f in candidates if (p:=self.point(f)) is not None]
            points.sort(reverse=True)
            self.previous=tuple(p[2] for p in points[:5])
            return self.previous,len(points),len(candidates)
        best=[]
        changed=[]
        entries=evaluated=0
        with closing(self.db.execute("SELECT file, ceiling FROM bounds ORDER BY ceiling DESC, file")) as cursor:
            for file,ceiling in cursor:
                entries+=1
                if len(best)==5 and ceiling<best[0][0]:
                    break
                evaluated+=1
                score,neg_rank,f,upper=self.point(file)
                assert score<=ceiling
                if upper!=ceiling:
                    changed.append((upper,file))
                entry=(score,neg_rank,f)
                if len(best)<5:
                    heapq.heappush(best,entry)
                elif entry>best[0]:
                    heapq.heapreplace(best,entry)
        self.db.executemany("UPDATE bounds SET ceiling=? WHERE file=?",changed)
        return tuple(v[2] for v in sorted(best,reverse=True)),evaluated,entries
