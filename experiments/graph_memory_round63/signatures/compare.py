"""Measure two physical SQLite representations of the same two rolling graph scores."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"slots"))
from physical import initial, open_connection, UPSERT, footprint, independent_scores, read, write
from slots import advance,decode,encode

PROTOCOL="cf753bb3672b059aa8aea3ddeaeaefabd17bef96900230799eae158416bb6cf7"
SOURCE=HERE.parent/"panel/events.json.gz"
MODES=("split_join","signatures")
TERMS=("count","half")
INTERFACES=("source","positive")

def pack(entries):
    data=bytearray()
    last=-1
    for f,mask in sorted(entries.items()):
        assert f>last and 0<mask<256
        gap=f-last-1
        while gap>=128:
            data.append(128+(gap&127))
            gap >>= 7
        data.extend((gap,mask))
        last=f
    return bytes(data)


def unpack(data):
    pos=0
    last=-1
    values={}
    while pos<len(data):
        gap=shift=0
        while True:
            byte=data[pos]
            pos+=1
            gap|=(byte&127)<<shift
            if byte<128:
                break
            shift+=7
        last+=gap+1
        values[last]=data[pos]
        assert values[last]
        pos+=1
    return values


def masks_advance(old,anchor,members):
    updated={f:m>>1 for f,m in old.items() if m>>1}
    for f in members:
        if f!=anchor:
            updated[f]=updated.get(f,0)|128
    return updated


def apply_event(db,addresses,step,names,mode):
    cost=Counter()
    for name in names:
        if name not in addresses:
            i=len(addresses)
            addresses[name]=i
            db.execute("INSERT INTO catalog(id,name) VALUES(?,?)",(i,name))
            cost["catalog_inserts"]+=1
    members=sorted(addresses[p] for p in names)
    event=encode(members)
    db.execute("INSERT OR REPLACE INTO recent VALUES(?,?)",(step%32,event))
    cost["prior_row_writes"]+=1
    cost["prior_blob_written"]+=len(event)
    if members:
        db.execute("INSERT INTO event VALUES(?,?,?)",(step,event,len(members)))
        cost["event_inserts"]+=1
        cost["event_blob_written"]+=len(event)
    for f in members:
        cols="body,mask" if mode=="split_join" else "body"
        row=db.execute("SELECT "+cols+" FROM posting WHERE id=?",(f,)).fetchone()
        old=row[0] if row else b""
        cost["index_selects"]+=1
        cost["index_rows_read"]+=int(row is not None)
        cost["index_blob_read"]+=len(old)
        if mode=="split_join":
            mark,refs=advance(row[1] if row else 0,decode(old),step,len(members)>1)
            data=encode(refs)
            cost["integer_fields_read"]+=int(row is not None)
        else:
            prior=unpack(old)
            result=masks_advance(prior,f,members)
            cost["previous_neighbors_considered"]+=len(prior)
            cost["positive_neighbors_offered"]+=len(members)-1
            data=pack(result)
            mark=None
        if data:
            db.execute(UPSERT,(f,data,mark))
            cost["upserts"]+=1
            cost["index_blob_written"]+=len(data)
            cost["integer_fields_written"]+=int(mark is not None)
        elif row:
            db.execute("DELETE FROM posting WHERE id=?",(f,))
            cost["deletes"]+=1
    return dict(cost)


def context(db,anchor):
    ids=[f for f, in db.execute("SELECT id FROM catalog")]
    pool=[f for f in ids if f!=anchor]
    prior=Counter()
    stats=Counter(catalog_rows=len(ids))
    for body, in db.execute("SELECT body FROM recent"):
        prior.update(decode(body))
        stats.update(prior_bytes=len(body),prior_rows=1)
    return pool,prior,dict(stats)


def lookup(db,anchor,mode,interface):
    stats=Counter(sql_statements=1)
    if mode=="signatures":
        if interface=="source":
            query="SELECT body FROM posting WHERE id=?"
        else:
            query="SELECT coalesce((SELECT body FROM posting WHERE id=?),X'')"
        row=db.execute(query,(anchor,)).fetchone()
        data=row[0] if row else b""
        stats.update(blob_bytes=len(data),rows=int(row is not None))
        return unpack(data),dict(stats)

    def coordinates(blob,mask):
        stats.update(ref_calls=1,ref_blob_input=len(blob),ref_int_inputs=1)
        refs=decode(blob)
        weights=[128>>age for age in reversed(range(8)) if mask&(1<<age)]
        assert len(refs)==len(weights)
        result=json.dumps([f*256+w for f,w in zip(refs,weights)],separators=(",",":"))
        stats["json_intermediate_bytes"]+=len(result)
        return result

    db.create_function("coords",2,coordinates)
    join=""" FROM posting AS p CROSS JOIN json_each(coords(p.body,p.mask)) AS ref
             JOIN event AS e ON e.id=(ref.value >> 8)
             WHERE p.id=? AND e.size>1"""
    def add(masks,body,weight):
        for f in decode(body):
            if f!=anchor:
                masks[f]=masks.get(f,0)|weight
    if interface=="source":
        masks={}
        for body,weight in db.execute("SELECT e.body, (ref.value & 255)"+join,(anchor,)):
            add(masks,body,weight)
            stats.update(blob_bytes=len(body),returned_integers=1,rows=1)
        return masks,dict(stats)

    class Accumulate:
        def __init__(self):
            self.masks={}
        def step(self,body,weight):
            stats.update(aggregate_steps=1,aggregate_blob_input=len(body),aggregate_int_inputs=1)
            add(self.masks,body,weight)
        def finalize(self):
            return pack(self.masks)

    db.create_aggregate("combine_masks",2,Accumulate)
    sql="SELECT coalesce(combine_masks(e.body,ref.value & 255),X'')"+join
    data=db.execute(sql,(anchor,)).fetchone()[0]
    stats.update(blob_bytes=len(data),rows=1)
    return unpack(data),dict(stats)


def rank(pool,prior,masks):
    out={}
    for name in TERMS:
        scores={f:m.bit_count() if name=="count" else m for f,m in masks.items()}
        top=sorted(pool,key=lambda f:(-scores.get(f,0),-prior[f],f))[:8]
        out[name]=[[f,scores.get(f,0)] for f in top]
    return out


def project(path,stream,truth,mode):
    initial(path)
    db=open_connection(path)
    addresses={}
    rows=[]
    cutoff=min(truth) if truth else len(stream)//2
    try:
        for step,(sha,raw) in enumerate(stream):
            names=raw if len(raw)<=64 else []
            row={"step":step}
            if step==cutoff:
                db.close()
                db=open_connection(path)
                addresses=dict(db.execute("SELECT name,id FROM catalog"))
            if step in truth:
                q=truth[step]
                anchor=addresses.get(q["anchor"],-1)
                assert q["sha"]==sha and q["anchor_id"]==anchor
                pool,prior,shared=context(db,anchor)
                source,stats=lookup(db,anchor,mode,"source")
                positive,sql_stats=lookup(db,anchor,mode,"positive")
                assert source==positive
                ranks=rank(pool,prior,source)
                assert ranks["count"]==q["ranks"]["anchor8"]
                row.update(anchor=anchor,ranks=ranks,stats={"source":stats,"positive":sql_stats},
                           positive_mask=pack(positive).hex(),shared=shared)
            with db:
                row["write"]=apply_event(db,addresses,step,names,mode)
            rows.append(row)
        end=footprint(db,path)
        end["occupancy_rows"]=db.execute("SELECT count(mask) FROM posting").fetchone()[0]
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
    finally:
        db.close()
    return dict(cutoff=cutoff,footprint=end,rows=rows)


def aggregate(case):
    totals={k:Counter() for k in ("source","positive","context","write","suffix_write")}
    for row in case["rows"]:
        totals["write"].update(row["write"])
        if row["step"]>=case["cutoff"]:
            totals["suffix_write"].update(row["write"])
        if "stats" in row:
            for label,c in row["stats"].items():
                totals[label].update(c)
            totals["context"].update(row["shared"])
            totals["context"]["queries"]+=1
    totals["footprint"]=Counter({k:v for k,v in case["footprint"].items() if isinstance(v,int)})
    return {k:dict(v) for k,v in totals.items()}


def summarize(raw):
    projects={}
    totals={}
    for repo,modes in raw.items():
        projects[repo]={mode:aggregate(case) for mode,case in modes.items()}
        left,right=[modes[m] for m in MODES]
        for a,b in zip(left["rows"],right["rows"],strict=True):
            if "stats" in a:
                for key in ("anchor","ranks","positive_mask","shared"):
                    assert a[key]==b[key]
                assert a["stats"]["positive"]["blob_bytes"]==b["stats"]["positive"]["blob_bytes"]
        for mode,values in projects[repo].items():
            for kind,stats in values.items():
                totals.setdefault(mode,{}).setdefault(kind,Counter()).update(stats)
    return dict(projects=projects,totals=totals,source_sha256=sha256(SOURCE.read_bytes()).hexdigest(),
                protocol_lf_sha256=PROTOCOL,sqlite=sqlite3.sqlite_version)


def run():
    assert sha256((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==PROTOCOL
    streams=read(SOURCE)
    runs={}
    with TemporaryDirectory(dir=HERE,prefix=".trial-") as tmp:
        for j,(repo,stream) in enumerate(streams.items()):
            truth={r["step"]:r for r in independent_scores(stream)["rows"]}
            runs[repo]={mode:project(Path(tmp)/f"{j}-{mode}.sqlite",stream,truth,mode) for mode in MODES}
    return runs,summarize(runs)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    runs,summary=run()
    for name,obj in (("results.json",summary),("operations.json.gz",runs)):
        path=HERE/name
        if args.verify:
            assert read(path)==obj
        else:
            write(path,obj)
    print(summary["totals"]["split_join"]["source"],summary["totals"]["signatures"]["source"])
