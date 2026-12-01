"""Replay a physical SQLite store per repository and retention contract."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(BASE / "quality"))
from quality import evaluate as independent_scores

PROTO = "29e55e5d670a0a3966ff117ddb2e57941238d066d1b0eb0ef404689f584750b7"
METHODS = ("common/full", "common/last8", "owned/full", "owned/last8")


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def write(path, obj):
    text = json.dumps(obj, sort_keys=True, indent=2 if path.suffix!=".gz" else None,
                      separators=None if path.suffix!=".gz" else (",", ":")).encode()
    path.write_bytes(gzip.compress(text, mtime=0) if path.suffix==".gz" else text+b"\n")


def encode(values):
    out = bytearray()
    last = -1
    for value in values:
        assert value > last
        gap = value-last-1
        while gap >= 128:
            out.append((gap & 127) | 128)
            gap >>= 7
        out.append(gap)
        last = value
    return bytes(out)


def decode(blob):
    values = []
    last = -1
    gap = shift = 0
    for part in blob:
        gap |= (part & 127) << shift
        if part < 128:
            last += 1+gap
            values.append(last)
            gap = shift = 0
        else:
            shift += 7
    assert shift==0
    return values


def footprint(db, path):
    groups = "SELECT name,count(*),sum(pgsize) FROM dbstat GROUP BY name ORDER BY name"
    try:
        by_table = {name:[pages, size] for name,pages,size in db.execute(groups)}
    except sqlite3.OperationalError as ex:
        if "no such table" not in str(ex) or not shutil.which("sqlite3"):
            raise
        response = subprocess.check_output(["sqlite3","-readonly",str(path),groups],text=True)
        by_table = {}
        for line in response.splitlines():
            name,pages,size = line.split("|")
            by_table[name] = [int(pages),int(size)]
    result = {"table_pages_and_bytes":by_table, "file_bytes":path.stat().st_size,
              "free_pages":db.execute("PRAGMA freelist_count").fetchone()[0]}
    assert result["file_bytes"] == sum(x[1] for x in by_table.values()) + 4096*result["free_pages"]
    for table in ("posting","event","recent"):
        result[table+"_rows"],result[table+"_blob"] = db.execute(
            f"SELECT count(*),coalesce(sum(length(body)),0) FROM {table}").fetchone()
    result["catalog_rows"],result["catalog_name_bytes"] = db.execute(
        "SELECT count(*),coalesce(sum(length(cast(name AS blob))),0) FROM catalog").fetchone()
    return result


def make_schema(db):
    db.execute("PRAGMA page_size=4096")
    db.execute("PRAGMA auto_vacuum=NONE")
    db.execute("PRAGMA journal_mode=DELETE")
    db.execute("PRAGMA synchronous=OFF")
    db.executescript("""
        CREATE TABLE catalog(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE recent(slot INTEGER PRIMARY KEY, body BLOB NOT NULL);
        CREATE TABLE event(id INTEGER PRIMARY KEY, body BLOB NOT NULL, refs INTEGER);
        CREATE TABLE posting(id INTEGER PRIMARY KEY, body BLOB NOT NULL);
    """)


def lookup(db, anchor):
    cost = Counter()
    pool = [id_ for id_, in db.execute("SELECT id FROM catalog") if id_!=anchor]
    cost["catalog_rows"] = len(pool) + int(anchor>=0)
    prior = Counter()
    for packed, in db.execute("SELECT body FROM recent"):
        prior.update(decode(packed))
        cost["prior_rows"] += 1
        cost["prior_bytes"] += len(packed)
    row = db.execute("SELECT body FROM posting WHERE id=?", (anchor,)).fetchone()
    cost["posting_selects"]=1
    ids=[]
    if row:
        ids = decode(row[0])
        cost["posting_rows"]=1
        cost["posting_bytes"]=len(row[0])
    scores = Counter()
    for start in range(0,len(ids),300):
        batch=ids[start:start+300]
        statement="SELECT body FROM event WHERE id IN ("+",".join("?"*len(batch))+")"
        rows=db.execute(statement, batch).fetchall()
        assert len(rows)==len(batch)
        cost["event_selects"]+=1
        for packed, in rows:
            scores.update(decode(packed))
            cost["event_rows"]+=1
            cost["event_bytes"]+=len(packed)
    result=sorted(pool,key=lambda i:(-scores[i],-prior[i],i))[:8]
    cost["primary_bytes"]=cost["posting_bytes"]+cost["event_bytes"]
    return [[i,scores[i]] for i in result],dict(cost)


def apply_event(db, address, step, names, contract, short):
    cost=Counter()
    members=[]
    for name in names:
        if name not in address:
            idx=len(address)
            address[name]=idx
            db.execute("INSERT INTO catalog(id,name) VALUES (?,?)",(idx,name))
            cost["catalog_inserts"]+=1
            cost["catalog_name_written"]+=len(name.encode())
        members.append(address[name])
    packed=encode(sorted(members))
    db.execute("INSERT OR REPLACE INTO recent VALUES(?,?)",(step%32,packed))
    cost["prior_writes"]=1
    cost["prior_written"]=len(packed)
    if not members:
        return dict(cost)
    use_for_ranking=short or len(members)>1
    if contract=="common" or use_for_ranking:
        initial_refs=len(members) if contract=="owned" and short else None
        db.execute("INSERT INTO event VALUES(?,?,?)",(step,packed,initial_refs))
        cost["event_inserts"]+=1
        cost["event_written"]+=len(packed)
    if not use_for_ranking:
        return dict(cost)
    dropped=Counter()
    for i in members:
        old=db.execute("SELECT body FROM posting WHERE id=?",(i,)).fetchone()
        source=old[0] if old else b""
        cost["posting_selects"]+=1
        cost["posting_rows_read"]+=int(old is not None)
        cost["posting_read"]+=len(source)
        incident=decode(source)
        incident.append(step)
        if short and len(incident)>8:
            dropped[incident.pop(0)]+=1
        blob=encode(incident)
        db.execute("INSERT OR REPLACE INTO posting VALUES(?,?)",(i,blob))
        cost["posting_replacements"]+=1
        cost["posting_written"]+=len(blob)
    cost["expired_links"]+=sum(dropped.values())
    if contract=="owned" and short:
        for older,count in dropped.items():
            db.execute("UPDATE event SET refs=refs-? WHERE id=?",(count,older))
            assert db.execute("SELECT changes()").fetchone()[0]==1
            cost["ref_updates"]+=1
            db.execute("DELETE FROM event WHERE id=? AND refs=0",(older,))
            cost["delete_statements"]+=1
            cost["deleted_rows"]+=db.execute("SELECT changes()").fetchone()[0]
    return dict(cost)


def check_owned(db, contract, short):
    if contract!="owned" or not short:
        return
    used=Counter(j for row, in db.execute("SELECT body FROM posting") for j in decode(row))
    saved=dict(db.execute("SELECT id,refs FROM event"))
    assert saved==dict(used) and all(0<x for x in saved.values())


def simulate(path, stream, oracle, published, contract, short):
    address={}
    reads, write_parts=Counter(), {"before":Counter(),"suffix":Counter()}
    rows=[]
    cutoff=min(oracle)
    key="anchor8" if short else "graph"
    parent_index=1 if short else 0
    with closing(sqlite3.connect(path)) as db:
        make_schema(db)
        for t,(sha,raw) in enumerate(stream):
            names=raw if len(raw)<=64 else []
            row={"step":t}
            if t==cutoff:
                midpoint=footprint(db,path)
            if t in oracle:
                archived=published[t]
                answer=oracle[t]
                anchor=address.get(archived["anchor"],-1)
                assert archived["sha"]==sha and archived["anchor_id"]==anchor
                ranks,metrics=lookup(db,anchor)
                assert ranks==answer["ranks"][key]
                assert [v[0] for v in ranks]==archived["parents"][parent_index][:8]
                assert [v[0] for v in ranks]==archived["orders"][0 if short else 4]
                row.update(anchor=anchor,ranks=ranks,read=metrics)
                reads.update(metrics)
            with db:
                row["write"]=apply_event(db,address,t,names,contract,short)
            write_parts["before" if t<cutoff else "suffix"].update(row["write"])
            rows.append(row)
        check_owned(db,contract,short)
        final=footprint(db,path)
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
    assert final["file_bytes"]==path.stat().st_size
    return {"midpoint":midpoint,"final":final,"n":len(oracle),"reads":dict(reads),
            "writes":{part:dict(c) for part,c in write_parts.items()}},rows


def run():
    protocol_hash=hashlib.sha256((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()
    assert protocol_hash==PROTO
    src=BASE/"rank_panel"/"events.json.gz"
    predictions=BASE/"online_ranking"/"fresh-rows.json.gz"
    events=read(src)
    frozen=read(predictions)["cases"]["B"]
    assert set(events)==set(frozen) and len(events)==5
    results, logs={},{}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".sqlite-") as work:
        for i,(repo,stream) in enumerate(sorted(events.items())):
            answer={r["step"]:r for r in independent_scores(stream)["rows"]}
            pub={r["step"]:r for r in frozen[repo]["rows"] if r["measured"]}
            assert set(pub)==set(answer)
            for j,mode in enumerate(METHODS):
                contract,policy=mode.split("/")
                key=f"{repo}/{mode}"
                results[key],logs[key]=simulate(Path(work)/f"{i}-{j}.sqlite",stream,answer,pub,contract,policy=="last8")
    totals={}
    for mode in METHODS:
        selected=[results[f"{r}/{mode}"] for r in events]
        out={"queries":sum(v["n"] for v in selected)}
        for part in ("reads","final","midpoint"):
            c=Counter()
            for v in selected:
                c.update({k:n for k,n in v[part].items() if isinstance(n,int)})
            out[part]=dict(c)
        for phase in ("before","suffix"):
            c=Counter()
            for v in selected:
                c.update(v["writes"][phase])
            out["write_"+phase]=dict(c)
        totals[mode]=out
    assert all(v["queries"]==382 for v in totals.values())
    for method in ("full","last8"):
        assert totals["common/"+method]["reads"]==totals["owned/"+method]["reads"]
    return {"sources":{str(p.relative_to(BASE)).replace("\\","/"):hash_file(p) for p in (src,predictions)},
            "protocol_lf_sha256":PROTO,"totals":totals,"projects":results}, logs


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify",action="store_true",help="Repeat the complete SQLite experiment and compare without editing artifacts.")
    a=ap.parse_args()
    res,logs=run()
    if a.verify:
        assert res==read(HERE/"results.json")
        assert logs==read(HERE/"operations.json.gz")
    else:
        write(HERE/"results.json",res)
        write(HERE/"operations.json.gz",logs)
    print("Physical replay exact on 382 reads, five repositories, four database policies.")
