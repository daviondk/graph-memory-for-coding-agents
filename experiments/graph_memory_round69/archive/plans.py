"""SQLite layouts serving historical possible-winner enumeration and point membership."""
from pathlib import Path
import sqlite3
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"suffix"))
from index import DeadlineIndex,closure

LAYOUTS=("raw","snapshot","promotion_rows","promotion_blob","answers")
H=16
K=3


def uint(x):
    assert x>=0
    data=bytearray()
    while x>=128:
        data.append((x&127)|128)
        x>>=7
    data.append(x)
    return bytes(data)


def get_at(blob,i):
    v=shift=0
    while True:
        t=blob[i]
        i+=1
        v|=(t&127)<<shift
        if t<128:
            return v,i
        shift+=7


def unpack(blob):
    i=0
    while i<len(blob):
        v,i=get_at(blob,i)
        yield v


def encode_list(vals):
    return b"".join(uint(v) for v in vals)


def entries(es):
    return encode_list(v for p,d in sorted(es.items()) for v in (p,d))


def parse_pairs(blob):
    it=iter(unpack(blob))
    return zip(it,it,strict=True)


def ready(values):
    dictionary=[]
    unique={}
    order=[]
    for group in values:
        key=tuple(sorted(group))
        if key not in unique:
            unique[key]=len(dictionary)
            dictionary.append(encode_list(key))
        order.append(unique[key])
    # Offsets are shared by equal answers. H<=16. Offset scan, body decode only for selected answer.
    return (bytes([len(order),*order,len(dictionary)])+encode_list(len(x) for x in dictionary)
            +b"".join(dictionary))


def ready_read(blob,length):
    n=blob[0]
    target=blob[length]
    i=n+2
    sizes=[]
    for _ in range(blob[n+1]):
        size,i=get_at(blob,i)
        sizes.append(size)
    start=i+sum(sizes[:target])
    return tuple(unpack(blob[start:start+sizes[target]]))


def point_in_raw(events,candidate):
    shared=None
    for _,ps in events:
        if candidate not in ps:
            continue
        overlap=set(ps)
        shared=overlap if shared is None else shared & overlap
        if sum(q in shared for q in ps[:ps.index(candidate)])<K:
            return True
    return False


def prepare(streams,mode):
    states=[]
    values=[]
    for sid,stream in enumerate(streams):
        index=DeadlineIndex(H,K)
        last={}
        for t,(den,paths) in enumerate(stream):
            states.append((sid,t))
            if mode=="raw":
                values.append((sid,t,encode_list((den,*paths))))
                continue
            if mode=="answers":
                answers=[closure(stream[t+1-n:t+1],K) for n in range(1,min(t+1,H)+1)]
                values.append((sid,t,ready(answers)))
                continue
            index.add((den,paths))
            current={p:d for p,d in index.deadlines.items() if d>=max(0,t-H+1)}
            promotions={p:d for p,d in current.items() if d>last.get(p,-1)}
            if mode=="snapshot":
                values.append((sid,t,entries({p:t-d for p,d in current.items()})))
            elif mode=="promotion_blob":
                if promotions:
                    values.append((sid,t,entries({p:t-d for p,d in promotions.items()})))
            elif mode=="promotion_rows":
                values.extend((sid,p,t,d) for p,d in promotions.items())
            else:
                raise ValueError(mode)
            last=current
    return states,values


def build(path,mode,states,values):
    db=sqlite3.connect(path)
    db.execute("PRAGMA page_size=4096")
    db.execute("CREATE TABLE state(s INTEGER,t INTEGER,PRIMARY KEY(s,t)) WITHOUT ROWID")
    db.executemany("INSERT INTO state VALUES(?,?)",states)
    if mode=="promotion_rows":
        db.execute("CREATE TABLE promotion(s INTEGER,p INTEGER,t INTEGER,d INTEGER,PRIMARY KEY(s,p,t)) WITHOUT ROWID")
        db.executemany("INSERT INTO promotion VALUES(?,?,?,?)",values)
        db.execute("CREATE INDEX ranges ON promotion(s,t,d,p)")
    else:
        db.execute("CREATE TABLE body(s INTEGER,t INTEGER,b BLOB,PRIMARY KEY(s,t)) WITHOUT ROWID")
        db.executemany("INSERT INTO body VALUES(?,?,?)",values)
    db.commit()
    db.close()


def query(db,mode,q):
    s,l,r,p=q
    if mode=="promotion_rows":
        if p is None:
            rows=db.execute("SELECT DISTINCT p FROM promotion WHERE s=? AND t BETWEEN ? AND ? AND d>=? ORDER BY p",
                            (s,l,r,l))
            return tuple(row[0] for row in rows)
        row=db.execute("SELECT d FROM promotion WHERE s=? AND p=? AND t<=? ORDER BY t DESC LIMIT 1",(s,p,r)).fetchone()
        return row is not None and row[0]>=l
    if mode in ("snapshot","answers"):
        blob=db.execute("SELECT b FROM body WHERE s=? AND t=?",(s,r)).fetchone()[0]
        if mode=="answers":
            files=ready_read(blob,r-l+1)
        elif p is None:
            files=tuple(i for i,dist in parse_pairs(blob) if r-dist>=l)
        else:
            return any(i==p and r-dist>=l for i,dist in parse_pairs(blob))
        return files if p is None else p in files
    rows=db.execute("SELECT t,b FROM body WHERE s=? AND t BETWEEN ? AND ? ORDER BY t",(s,l,r))
    if mode=="promotion_blob":
        if p is not None:
            return any(i==p and t-dist>=l for t,blob in rows for i,dist in parse_pairs(blob))
        return tuple(sorted({i for t,blob in rows for i,dist in parse_pairs(blob) if t-dist>=l}))
    events=[]
    for _,blob in rows:
        den,*members=unpack(blob)
        events.append((den,members))
    return tuple(sorted(closure(events,K))) if p is None else point_in_raw(events,p)
