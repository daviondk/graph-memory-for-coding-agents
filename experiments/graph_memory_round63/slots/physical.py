"""SQLite replay of exact short-window query implementations; all methods share one event schema."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import tempfile

from slots import R62, advance, decode, encode
from run import footprint, independent_scores, read, write

HERE=Path(__file__).resolve().parent
PROTO="e05313a16ca77d587e9879380c4b1382594cae18fe5a9c3d9ecd1d48a4279676"
MODES=("dense","predicate","packed","split","dense_join","split_join")
SPARSE={"packed","split","split_join"}
JOIN={"dense_join","split_join"}
PATHS={"A":R62/"panel/events.json.gz","B":R62/"confirmation/events.json.gz",
       "C":R62/"rank_panel/events.json.gz","fresh":HERE.parent/"panel/events.json.gz"}
UPSERT="INSERT INTO posting(id,body,mask) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body,mask=excluded.mask"


def initial(path):
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA page_size=4096")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA auto_vacuum=NONE")
        db.executescript("""
            CREATE TABLE event(id INTEGER PRIMARY KEY, body BLOB NOT NULL, size INTEGER NOT NULL);
            CREATE TABLE recent(slot INTEGER PRIMARY KEY,body BLOB NOT NULL);
            CREATE TABLE catalog(id INTEGER PRIMARY KEY,name TEXT NOT NULL);
            CREATE TABLE posting(id INTEGER PRIMARY KEY,body BLOB NOT NULL,mask INTEGER);
        """)


def open_connection(path):
    db=sqlite3.connect(path)
    db.execute("PRAGMA synchronous=OFF")
    return db


def write_event(db, catalog, step, names, mode):
    updated=Counter()
    members=[]
    for name in names:
        if name not in catalog:
            catalog[name]=len(catalog)
            db.execute("INSERT INTO catalog(id,name) VALUES(?,?)",(catalog[name],name))
        members.append(catalog[name])
    body=encode(sorted(members))
    db.execute("INSERT OR REPLACE INTO recent VALUES(?,?)",(step%32,body))
    if not members:
        return updated
    db.execute("INSERT INTO event VALUES(?,?,?)",(step,body,len(members)))
    positive=len(members)>1
    for anchor in members:
        if mode in {"split","split_join"}:
            row=db.execute("SELECT body,mask FROM posting WHERE id=?",(anchor,)).fetchone()
            if row:
                updated["mask_integers_read"]+=1
        else:
            row=db.execute("SELECT body FROM posting WHERE id=?",(anchor,)).fetchone()
        old=row[0] if row else b""
        updated["posting_selects"]+=1
        updated["posting_read"]+=len(old)
        if mode in SPARSE:
            if mode=="packed":
                mask,refs=(old[0],decode(old[1:])) if row else (0,[])
            else:
                mask,refs=(row[1],decode(old)) if row else (0,[])
            mask,refs=advance(mask,refs,step,positive)
            if not refs:
                if row:
                    db.execute("DELETE FROM posting WHERE id=?",(anchor,))
                    updated["deletes"]+=1
                else:
                    updated["zero_update_skipped"]+=1
                continue
            if mode=="packed":
                data=bytes([mask])+encode(refs)
                mark=None
            else:
                data=encode(refs)
                mark=mask
                updated["mask_integers_written"]+=1
        else:
            data=encode((decode(old)+[step])[-8:])
            mark=None
        db.execute(UPSERT,(anchor,data,mark))
        updated["upserts"]+=1
        updated["posting_written"]+=len(data)
    return updated


def read_graph(db,anchor,mode):
    cost=Counter()
    pool=[i for i, in db.execute("SELECT id FROM catalog") if i!=anchor]
    cost["catalog_rows"]=len(pool)+int(anchor>=0)
    prior=Counter()
    for body, in db.execute("SELECT body FROM recent"):
        prior.update(decode(body))
        cost["prior_bytes"]+=len(body)
    if mode in JOIN:
        # The UDF lives on SQLite's side of this application protocol. It decodes
        # only an index row, not source events; meter its own input separately.
        def array(body):
            cost["udf_calls"]+=1
            cost["udf_input_bytes"]+=len(body)
            return json.dumps(decode(body),separators=(",",":"))
        db.create_function("refs_json",1,array)
        sql="""SELECT e.body FROM posting AS p CROSS JOIN json_each(refs_json(p.body)) AS ref
               JOIN event AS e ON e.id=ref.value WHERE p.id=? AND e.size>1"""
        sql_args=(anchor,)
    else:
        row=db.execute("SELECT body FROM posting WHERE id=?",(anchor,)).fetchone()
        cost["posting_selects"]+=1
        if row:
            data=row[0]
            refs=decode(data[1:] if mode=="packed" else data)
            cost["posting_bytes"]+=len(data)
        else:
            refs=[]
        sql=None
        if refs:
            sql="SELECT body FROM event WHERE id IN ("+",".join("?" for _ in refs)+")"
            if mode=="predicate":
                sql+=" AND size>1"
            sql_args=tuple(refs)
    scores=Counter()
    if sql:
        cost["body_or_join_selects"]+=1
        for body, in db.execute(sql,sql_args):
            cost["event_bytes"]+=len(body)
            cost["event_rows"]+=1
            scores.update(decode(body))
    top=sorted(pool,key=lambda i:(-scores[i],-prior[i],i))[:8]
    cost["primary_bytes"]=cost["posting_bytes"]+cost["event_bytes"]
    return [[i,scores[i]] for i in top],dict(cost)


def simulate(path,stream,gold,mode):
    initial(path)
    db=open_connection(path)
    catalog={}
    rows=[]
    resets=0
    restore_at=min(gold,default=len(stream)//2)
    try:
        for index,(sha,paths) in enumerate(stream):
            if index==restore_at:
                db.close()
                db=open_connection(path)
                catalog=dict(db.execute("SELECT name,id FROM catalog"))
                resets+=1
            row={"step":index}
            if index in gold:
                q=gold[index]
                anchor=catalog.get(q["anchor"],-1)
                ranked,stats=read_graph(db,anchor,mode)
                assert q["sha"]==sha and q["ranks"]["anchor8"]==ranked
                row.update(anchor=anchor,rank=ranked,read=stats)
            with db:
                row["write"]=dict(write_event(db,catalog,index,paths if len(paths)<=64 else [],mode))
            rows.append(row)
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
        end=footprint(db,path)
        end["non_null_mask_rows"]=db.execute("SELECT count(mask) FROM posting").fetchone()[0]
        if mode in SPARSE:
            assert all(data for data, in db.execute("SELECT body FROM posting"))
        assert resets==1
    finally:
        db.close()
    return dict(rows=rows,footprint=end,reopened=resets)


def project(job):
    panel,repo,stream=job
    oracle={q["step"]:q for q in independent_scores(stream)["rows"]}
    reference=None
    if panel=="C":
        reference=read(R62/"retention_cost/operations.json.gz")[repo+"/common/last8"]
    out={}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".trial-") as tmp:
        for i,mode in enumerate(MODES):
            path=Path(tmp)/f"{i}.sqlite"
            obj=simulate(path,stream,oracle,mode)
            if mode=="dense" and reference is not None:
                for local,prev in zip(obj["rows"],reference,strict=True):
                    if "read" in local:
                        assert local["rank"]==prev["ranks"]
                        for field in ("posting_bytes","event_bytes","event_rows","prior_bytes","primary_bytes"):
                            assert local["read"].get(field,0)==prev["read"].get(field,0)
            out[mode]=obj
    return panel+"/"+repo,out


def summarize(raw):
    totals={}
    repos={}
    for project,cases in raw["runs"].items():
        panel=project.split("/",1)[0]
        for mode,case in cases.items():
            tally=Counter()
            for row in case["rows"]:
                tally.update({"write_"+k:v for k,v in row["write"].items()})
                if "read" in row:
                    tally["queries"]+=1
                    tally.update({"read_"+k:v for k,v in row["read"].items()})
            tally.update({k:v for k,v in case["footprint"].items() if isinstance(v,int)})
            totals.setdefault(panel+"/"+mode,Counter()).update(tally)
            repos[project+"/"+mode]=dict(tally)
    return dict(totals=totals,projects=repos)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--fresh",action="store_true")
    p.add_argument("--verify",action="store_true")
    p.add_argument("--rerun",action="store_true",help="Reconstruct all SQLite files and compare with stored evidence.")
    p.add_argument("--workers",type=int,default=3)
    args=p.parse_args()
    assert sha256((HERE/"PROTOCOL.md").read_bytes()).hexdigest()==PROTO
    tag="fresh" if args.fresh else "development"
    groups=("fresh",) if args.fresh else ("A","B","C")
    src={g:sha256(PATHS[g].read_bytes()).hexdigest() for g in groups}
    arc=HERE/(tag+"-operations.json.gz")
    stats=HERE/(tag+"-results.json")
    if args.verify:
        raw=read(arc)
        assert raw["sources"]==src and raw["protocol"]==PROTO
    if not args.verify or args.rerun:
        jobs=[(g,r,stream) for g in groups for r,stream in read(PATHS[g]).items()]
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            cases=dict(pool.map(project,jobs))
        if args.verify:
            assert raw["runs"]==cases
        else:
            raw=dict(protocol=PROTO,sources=src,sqlite=sqlite3.sqlite_version,runs=cases)
            write(arc,raw)
    result=summarize(raw)
    if args.verify:
        assert result==read(stats)
    else:
        write(stats,result)
    print(tag,len(raw["runs"]),"repositories",sum(v.get("queries",0) for k,v in result["totals"].items() if k.endswith("/split")),"unique query positions")
