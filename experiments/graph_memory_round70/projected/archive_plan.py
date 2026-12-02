"""Call the released promotion-blob writer and reader, then select original SQLite edge rows."""
import sqlite3
import sys
from time import perf_counter
from base import EXP,K,UNIT,classes,extensions,ordering
from sqlite_plans import ROWS,TOP

sys.path.insert(0,str(EXP/"graph_memory_round69/archive"))
import plans as previous


def setup(path,bank):
    start=perf_counter()
    streams=[[(d,ps) for t,d,ps in seq] for _,seq in sorted(bank.items())]
    states,values=previous.prepare(streams,"promotion_blob")
    t=perf_counter()
    previous.build(path,"promotion_blob",states,values)
    return dict(prep_ms=(t-start)*1000,sqlite_build_and_check_ms=(perf_counter()-t)*1000,
                bytes=path.stat().st_size,index_rows=len(values),blob_bytes=sum(len(r[2]) for r in values))


class Archive:
    def __init__(self,path,raw):
        self.db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
        self.db.execute("PRAGMA query_only=ON")
        self.db.execute("BEGIN")
        self.raw=raw

    def close(self):
        self.db.close()

    def candidates(self,meta):
        s,l,n=meta
        return previous.query(self.db,"promotion_blob",(s,l,l+n-1,None))

    @staticmethod
    def add_filter(sql,ids):
        before,tail=sql.split(" GROUP BY " if " GROUP BY " in sql else " ORDER BY ",1)
        sep=" GROUP BY " if " GROUP BY " in sql else " ORDER BY "
        return before+" AND x.p IN ("+",".join("?"*len(ids))+")"+sep+tail

    def top(self,wid,mask):
        s,l,n=self.raw.meta(wid)
        ids=self.candidates((s,l,n))
        if not ids:return ()
        sql=self.add_filter(TOP,ids)
        return tuple(v[0] for v in self.raw.db.execute(sql,(s,l,l+n,mask,l,*ids,UNIT,K)))

    def classify(self,wid,m):
        s,l,n=self.raw.meta(wid)
        ids=self.candidates((s,l,n))
        events=[(0,1,[]) for _ in range(n)]
        if ids:
            for j,t,d,i,p in self.raw.db.execute(self.add_filter(ROWS,ids),(s,l,l+n,*ids)):
                prev=events[j-l][2]
                prev.append((i,p))
                events[j-l]=(t,d,prev)
        # One original source-mask per file also exposes nonwinning-but-present candidates.
        known=dict(self.raw.db.execute("SELECT p, sum(1 << (j-?)) FROM edge WHERE owner=? AND j>=? AND j<? GROUP BY p",(l,s,l,l+n)))
        return classes((ordering(events,mask) for mask in extensions(n,m)),known,m)
