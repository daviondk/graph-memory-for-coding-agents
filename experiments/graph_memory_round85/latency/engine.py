"""Local all-history retrieval. Only public width shapes are cached across sources."""
from functools import lru_cache
from operator import itemgetter
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
R84 = HERE.parents[1] / "graph_memory_round84"
sys.path.insert(0,str(R84/"general"))
import routes as general
from server import POOL, RAW

NAMES = ("PlusByte","UniformParts","Fused")
WORD = (1<<52)-1


@lru_cache(maxsize=None)
def tag_shape(name, d):
    widths = (general.wide.start(d,1),)*d if name=="PlusByte" else general.previous.widths(d)
    offset = 0
    fields = []
    for width in widths:
        fields.append((offset,(1<<width)-1))
        offset += width
    return tuple(fields)


def wide_possible(name, code, d, q):
    """First eliminate by the physically contiguous public-width fields."""
    bits = int.from_bytes(code,"little")
    for offset,mask in tag_shape(name,d):
        if (bits>>offset)&mask == q&mask:
            if name=="UniformParts":
                return True
            if mask==0:
                return True
            # A full initial-depth tag match still has to pass every saved later plane.
            depth, tags, _ = general.wide.inspect(code,d,1)
            return (q & ((1<<depth)-1)) in tags
    return False


def raw_match(code, d, q):
    bits = int.from_bytes(code,"big") >> ((-52*d)%8)
    for _ in range(d):
        if bits & WORD == q:
            return True
        bits >>= 52
    return False


class Archive:
    def __init__(self, mode):
        self.mode = mode
        self.limited = mode!="Fused"
        self.widths, self.codes, self.small, self.wide = [], [], [], []
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
            PRAGMA page_size=4096;
            CREATE TABLE archive(source BLOB PRIMARY KEY,width INTEGER NOT NULL,body BLOB NOT NULL) WITHOUT ROWID;
            CREATE TABLE posting(file INTEGER NOT NULL,source BLOB NOT NULL,ref INTEGER,
                                 PRIMARY KEY(file,source)) WITHOUT ROWID;
        """)
        if self.limited:
            self.db.execute("""CREATE TABLE payload(source BLOB NOT NULL,variant INTEGER NOT NULL,body BLOB NOT NULL,
                                PRIMARY KEY(source,variant)) WITHOUT ROWID""")
        self.sql = POOL if self.limited else RAW

    def append(self, words):
        idx,d = len(self.widths),len(words)
        key = idx.to_bytes(8,"big")
        body = general.previous.raw(words)
        self.widths.append(d)
        self.db.execute("INSERT INTO archive VALUES(?,?,?)",(key,d,body))
        if not self.limited:
            self.db.executemany("INSERT INTO posting VALUES(?,?,NULL)",[(q,key) for q in words])
            return
        if d<=4:
            self.codes.append(body)
            self.small.append(idx)
            return
        if self.mode=="PlusByte":
            code,state = general.wide.sketch(words,1)
            replies = [general.wide.reply(state,j) for j in range(d)]
        else:
            code,replies = general.previous.uniform_encode(words,True)
        self.codes.append(code)
        self.wide.append(idx)
        variants = dict.fromkeys(replies)
        numbers = {blob:i for i,blob in enumerate(variants)}
        self.db.executemany("INSERT INTO payload VALUES(?,?,?)",[(key,i,b) for b,i in numbers.items()])
        self.db.executemany("INSERT INTO posting VALUES(?,?,?)",[(q,key,numbers[b]) for q,b in zip(words,replies)])

    def lookup(self,q):
        return self.db.execute(self.sql,(q,)).fetchall()

    def read(self,q):
        if not self.limited:
            records = []
            for key,blob in self.lookup(q):
                idx = int.from_bytes(key,"big")
                records.append((idx,general.previous.unraw(blob,self.widths[idx])))
            return records
        found = [(i,general.previous.unraw(self.codes[i],self.widths[i])) for i in self.small
                 if raw_match(self.codes[i],self.widths[i],q)]
        if any(wide_possible(self.mode,self.codes[i],self.widths[i],q) for i in self.wide):
            for key,blob in self.lookup(q):
                idx = int.from_bytes(key,"big")
                code, d = self.codes[idx],self.widths[idx]
                if self.mode=="PlusByte":
                    words = general.wide.recover(code,d,q,blob,1)
                else:
                    words = general.previous.uniform_decode(code,d,q,blob)
                found.append((idx,words))
            found.sort(key=itemgetter(0))
        return found

    def close(self):
        self.db.commit()
        self.db.close()


class Traced(Archive):
    """Kept off the clock. Preserve exact SQL rows, including a SELECT with no hits."""
    def __init__(self, mode):
        super().__init__(mode)
        self.calls = []
        self.selects = 0
        self.db.set_trace_callback(self._trace)

    def _trace(self,sql):
        if sql.lstrip().upper().startswith("SELECT"):
            self.selects += 1

    def lookup(self,q):
        rows = super().lookup(q)
        self.calls.append(rows)
        return rows


