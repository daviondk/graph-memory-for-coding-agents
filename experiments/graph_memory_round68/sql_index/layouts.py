"""Five exact SQLite layouts for the same as-of withdrawal query."""
from functools import lru_cache
from itertools import chain
from math import lcm
from pathlib import Path
import sqlite3
import struct
import sys
from time import perf_counter_ns

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"archive"))
from project import intervention_masks
from solve import solve_family
from measure import get_uint, ordered, put_uint

PLANS=("normalized","packed_full","packed_minimum","material_rows","material_packed")
SCALE=lcm(*range(1,21))

def encode(groups):
    b=bytearray()
    for group in groups:
        put_uint(b,len(group))
        for x in group:
            put_uint(b,x)
    return bytes(b)

def decode_at(data,offset=0):
    length,at=get_uint(data,offset)
    out=[]
    for _ in range(length):
        v,at=get_uint(data,at);out.append(v)
    return tuple(out),at

def decode_groups(data,n,offset=0):
    out=[]
    for _ in range(n):
        group,offset=decode_at(data,offset);out.append(group)
    return out

@lru_cache(maxsize=32)
def modes(cold,hot):
    return intervention_masks(cold,hot)

def ranked(lists,dens,mask,width):
    weights={}
    if width:
        for i in reversed(range(len(lists))):
            if mask&(1<<i):
                w=SCALE//dens[i]
                for path in lists[i]:
                    weights[path]=weights.get(path,0)+w
    return tuple(sorted(weights,key=weights.get,reverse=True)[:width])

def answers(v,lists):
    dens=[e[1] for e in v["events"]]
    result=[]
    for pair in modes(v["cold"],len(dens)-v["cold"]):
        for active in pair:
            prefix=ranked(lists,dens,active,v["width"])
            result.append(encode((prefix,ordered(v["pool"],v["keep"],prefix,()),ordered(v["pool"],v["keep"],prefix,v["imports"]))))
    return result

def answer_page(groups):
    # At most 16 cells for the two contracts and 8 deletion masks, prefix and ordered outputs in each cell.
    header=bytearray();payload=bytearray();offsets={}
    for raw in groups:
        if raw not in offsets:
            offsets[raw]=2*len(groups)+len(payload)
            payload.extend(raw)
        header+=struct.pack("<H",offsets[raw])
    return bytes(header+payload)

def payloads(plan,versions):
    minimum_cache={}
    state=[];edge=[];material=[];nbytes=0;edgecount=0
    for v in versions:
        ev=v["events"];lists=[tuple(e[2]) for e in ev]
        header=encode(([e[0] for e in ev],[e[1] for e in ev]))
        cols=(v["id"],v["trace"],v["start"],v["source"],v["pool"],v["keep"],encode((v["imports"],)),v["cold"],header)
        value=None
        if plan=="normalized":
            for j,paths in enumerate(lists):
                edge.extend((v["id"],j,pos,p) for pos,p in enumerate(paths))
            edgecount+=sum(map(len,lists))
        elif plan.startswith("packed"):
            if plan=="packed_minimum":
                inp=tuple((d,paths) for (_,d,_),paths in zip(ev,lists))
                key=(inp,v["cold"],v["width"])
                if key not in minimum_cache:
                    family={mask for pair in modes(v["cold"],len(ev)-v["cold"]) for mask in pair}
                    solution=solve_family(inp,v["width"],family)
                    assert solution.exact
                    minimum_cache[key]=solution.events
                lists=[ps for _,ps in minimum_cache[key]]
                assert tuple(lists)==v["known_minimum"]
            value=encode(lists)
            edgecount+=sum(map(len,lists));nbytes+=len(value)
        else:
            cells=answers(v,lists)
            if plan=="material_rows":
                material.extend((v["id"],j//2,j%2,raw) for j,raw in enumerate(cells))
                nbytes+=sum(map(len,cells))
            else:
                value=answer_page(cells);nbytes+=len(value)
        state.append((*cols,value))
    return (state,edge,material),dict(edges=edgecount,answer_rows=len(material),payload_bytes=nbytes)

def create(file,plan,data):
    db=sqlite3.connect(file)
    try:
        db.execute("PRAGMA page_size=4096");db.execute("PRAGMA journal_mode=delete");db.execute("PRAGMA synchronous=full")
        db.execute("BEGIN")
        db.execute("CREATE TABLE state(v INTEGER PRIMARY KEY,trace INTEGER,start INTEGER,source INTEGER,pool INTEGER,keep INTEGER,imports BLOB,cold INTEGER,header BLOB,payload BLOB)")
        db.executemany("INSERT INTO state VALUES(?,?,?,?,?,?,?,?,?,?)",data[0])
        if plan=="normalized":
            db.execute("CREATE TABLE edge(v INTEGER,slot INTEGER,pos INTEGER,path INTEGER NOT NULL,PRIMARY KEY(v,slot,pos)) WITHOUT ROWID")
            db.executemany("INSERT INTO edge VALUES(?,?,?,?)",data[1])
        if plan=="material_rows":
            db.execute("CREATE TABLE ans(v INTEGER,mask INTEGER,refill INTEGER,payload BLOB NOT NULL,PRIMARY KEY(v,mask,refill)) WITHOUT ROWID")
            db.executemany("INSERT INTO ans VALUES(?,?,?,?)",data[2])
        db.execute("CREATE UNIQUE INDEX version ON state(trace,start)")
        db.commit()
    finally:
        db.close()

@lru_cache(maxsize=3)
def sql_for(size):
    values=",".join(["(?,?)"]*size)
    return f"""WITH chosen(s,w) AS (VALUES {values})
        SELECT e.path FROM chosen CROSS JOIN edge e ON e.slot=chosen.s
        WHERE e.v=? GROUP BY e.path
        ORDER BY SUM(chosen.w) DESC,MIN((6-e.slot)*32+e.pos) LIMIT ?"""

LOOKUP="""SELECT v,source,pool,keep,imports,cold,header,payload FROM state
          WHERE trace=? AND start<=? ORDER BY start DESC LIMIT 1"""

def respond(conn,plan,trace,step,deleted,refill,im):
    v,source,n,h,imp,cold,header,payload=conn.execute(LOOKUP,(trace,step)).fetchone()
    if plan.startswith("material"):
        if plan=="material_rows":
            data=conn.execute("SELECT payload FROM ans WHERE v=? AND mask=? AND refill=?",(v,deleted,refill)).fetchone()[0]
            off=0
        else:
            data=payload
            off=struct.unpack_from("<H",data,2*(2*deleted+refill))[0]
        pref,next_off=decode_at(data,off)
        if im:
            _,next_off=decode_at(data,next_off)
        top,_=decode_at(data,next_off)
        return source,pref,top
    width=min(2,max(0,min(3,n)-h))
    prefix=()
    if width:
        _,at=decode_at(header);dens,_=decode_at(header,at)
        active=modes(cold,len(dens)-cold)[deleted][refill]
        if active:
            if plan=="normalized":
                which=[(j,SCALE//d) for j,d in enumerate(dens) if active&(1<<j)]
                args=(*chain.from_iterable(which),v,width)
                prefix=tuple(x[0] for x in conn.execute(sql_for(len(which)),args))
            else:
                lists=decode_groups(payload,len(dens))
                prefix=ranked(lists,dens,active,width)
    imports=decode_at(imp)[0] if im else ()
    return source,prefix,tuple(ordered(n,h,prefix,imports))
