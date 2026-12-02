"""SQLite archive with an escape marker only on rows containing non-head promotions."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import sqlite3
from statistics import median
import sys
import tempfile
from time import perf_counter_ns

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"lossless"))
from storage import cut,get_at,head_ids,prepare,query,source
from plans import build,encode_list,uint
# Load the shared workload by path; both this directory and archive have a bench.py.
import importlib.util
spec=importlib.util.spec_from_file_location("archive_work",HERE.parent/"archive/bench.py")
shared=importlib.util.module_from_spec(spec)
spec.loader.exec_module(shared)
from bank import read,save

TAG=b"\x80\x00"
MODES=["raw","exceptions","tagged","answers_raw"]


def pack(blob):
    start,stop=cut(blob)
    raw=blob[stop:]
    assert not raw.startswith(TAG)
    return TAG+blob if stop>start else raw


def offsets(blob):
    if not blob.startswith(TAG):
        return 0,0
    size,start=get_at(blob,2)
    return start,start+size


def lookup(db,mode,q):
    if mode!="tagged":
        return query(db,mode,q)
    s,l,r,p=q
    result=set()
    rows=db.execute("SELECT t,b FROM body WHERE s=? AND t BETWEEN ? AND ? ORDER BY t",(s,l,r))
    for t,b in rows:
        i,end=offsets(b)
        if p is None:
            result.update(head_ids(b,end))
        elif any(v==p for v in head_ids(b,end)):
            return True
        while i<end:
            file,i=get_at(b,i)
            dist,i=get_at(b,i)
            if t-dist>=l:
                if p is None:
                    result.add(file)
                elif p==file:
                    return True
    return tuple(sorted(result)) if p is None else False


def measure(streams,verify,stored):
    requests=shared.workload(streams)
    samples=stored if verify else {m:{"all":[],"point":[]} for m in MODES}
    stats={}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".archive-") as work, ExitStack() as cleanup:
        dbs={}
        for m in MODES:
            states,rows=prepare(streams,"exceptions" if m=="tagged" else m)
            if m=="tagged":
                rows=[(s,t,pack(b)) for s,t,b in rows]
            path=Path(work)/(m+".db")
            build(path,"raw",states,rows)
            db=sqlite3.connect(path)
            cleanup.callback(db.close)
            dbs[m]=db
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA cache_size=-4096")
            assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
            db.execute("BEGIN")
            assert db.execute("SELECT count(*) FROM state").fetchone()[0]==len(states)
            size=payload_raw=marked=0
            fetched=list(db.execute("SELECT s,t,b FROM body ORDER BY s,t"))
            assert len(fetched)==sum(map(len,streams))
            for s,t,b in fetched:
                den,ps=streams[s][t]
                raw=encode_list((den,*ps))
                got=b[offsets(b)[1]:] if m=="tagged" else source(b,m)
                assert got==raw
                marked+=m=="tagged" and b.startswith(TAG)
                size+=len(b)
                payload_raw+=len(raw)
            stats[m]=dict(db_bytes=path.stat().st_size,payload=size,overhead=size-payload_raw,events=len(fetched))
            if m=="tagged":
                stats[m]["marked_events"]=marked
            for q,expected in requests:
                assert lookup(db,m,q)==expected
        if not verify:
            for i in range(6):
                order=MODES[i%3:]+MODES[:i%3]
                if i>=3:
                    order=list(reversed(order))
                for m in order:
                    for q,expected in requests:
                        at=perf_counter_ns()
                        got=lookup(dbs[m],m,q)
                        nanoseconds=perf_counter_ns()-at
                        assert got==expected
                        samples[m]["all" if q[3] is None else "point"].append(nanoseconds)
        for m in MODES:
            for k,raw_times in samples[m].items():
                n=sum((q[3] is None)==(k=="all") for q,_ in requests)
                assert len(raw_times)==6*n
                ordered=sorted(raw_times)
                stats[m][k]=dict(n=n,p95_us=round(ordered[(95*len(ordered)-1)//100]/1000,3),
                                 p50_us=round(median(ordered)/1000,3))
    return stats,samples


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    times=read(HERE/"times.json.gz") if args.verify else {}
    output={}
    for label,streams in shared.data():
        output[label],times[label]=measure(streams,args.verify,times.get(label))
        print(label,{m:(v["db_bytes"],v["overhead"],v["all"]["p95_us"]) for m,v in output[label].items()},flush=True)
    save(HERE/"results.json",output,args.verify)
    if not args.verify:
        save(HERE/"times.json.gz",times,False)
