"""Join the sorted-bound cursor and candidate features, keeping the scoring expression exact."""
from contextlib import closing
import heapq
from math import log1p
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from plans import Plan, POINT, WEIGHTS, value

JOINED=POINT.replace("SELECT f.file","SELECT b.ceiling,f.file").replace(
    "FROM files f LEFT JOIN reads r USING(file) WHERE f.file=?",
    """FROM bounds AS b INDEXED BY largest CROSS JOIN files f LEFT JOIN reads r ON r.file=f.file
       WHERE f.file=b.file ORDER BY b.ceiling DESC,b.file""")
assert JOINED!=POINT
NAMES=("Full","TwoScans","Point","Cursor","Terms","Combined")
FILE_SCAN="""SELECT file,last_search,position,best,width,count
             FROM files ORDER BY last_search DESC,position"""
READ_SCAN="""SELECT file,count FROM reads ORDER BY last_start DESC"""


def current_and_next(parts,age,read_rank):
    pos,best,width,repeats,opens,srank=parts
    w=WEIGHTS
    current=w[0]*(age==0)+w[1]*(1/(1+age))+w[2]*log1p(age)
    following=w[1]*(1/(2+age))+w[2]*log1p(age+1)
    terms=(w[3]*log1p(repeats),w[4]*(1/pos),w[5]*(1/best),w[6]*(1/width),
           w[7]*(1/srank),w[8]*log1p(opens),w[9]*(1/read_rank if read_rank else 0.))
    for term in terms:
        current+=term
        following+=term
    return current,following


class Optimized(Plan):
    def __init__(self,name):
        if name not in NAMES:
            raise ValueError(name)
        self.name=name
        super().__init__("Full" if name in ("Full","TwoScans") else "Next")

    def _compute(self):
        if self.name in ("Full","Point"):
            return super()._compute()
        if self.name=="TwoScans":
            ranks={f:(opens,rr) for rr,(f,opens) in enumerate(self.db.execute(READ_SCAN),1)}
            best=[]
            count=0
            for sr,(f,last,pos,record,width,repeats) in enumerate(self.db.execute(FILE_SCAN),1):
                opens,rr=ranks.get(f,(0,0))
                score=value((pos,record,width,repeats,opens,sr),self.step-last,rr)
                entry=(score,-sr,f)
                if len(best)<5:
                    heapq.heappush(best,entry)
                elif entry>best[0]:
                    heapq.heapreplace(best,entry)
                count+=1
            return tuple(x[2] for x in sorted(best,reverse=True)),count,count
        joined=self.name in ("Cursor","Combined")
        shared=self.name in ("Terms","Combined")
        sql=JOINED if joined else "SELECT ceiling,file FROM bounds ORDER BY ceiling DESC,file"
        best=[]
        changed=[]
        entries=evaluated=0
        with closing(self.db.execute(sql)) as cursor:
            for data in cursor:
                entries+=1
                ceiling,f=data[:2]
                if len(best)==5 and ceiling<best[0][0]:
                    break
                record=data[1:] if joined else self.db.execute(POINT,(f,)).fetchone()
                _,last,pos,record_best,width,repeats,opens,sr,rr=record
                parts=(pos,record_best,width,repeats,opens,sr)
                age=self.step-last
                if shared:
                    current,nxt=current_and_next(parts,age,rr)
                else:
                    current,nxt=value(parts,age,rr),value(parts,age+1,rr)
                assert current<=ceiling
                if nxt!=ceiling:
                    changed.append((nxt,f))
                entry=(current,-sr,f)
                if len(best)<5:
                    heapq.heappush(best,entry)
                elif entry>best[0]:
                    heapq.heapreplace(best,entry)
                evaluated+=1
        self.db.executemany("UPDATE bounds SET ceiling=? WHERE file=?",changed)
        return tuple(v[2] for v in sorted(best,reverse=True)),evaluated,entries
