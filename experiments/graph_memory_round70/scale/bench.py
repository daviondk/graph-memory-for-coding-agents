"""Measure exact random historical queries as the archive grows beyond a handful of database pages."""
import argparse
from bisect import bisect_right
from contextlib import ExitStack
from hashlib import sha256
import itertools
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
import sys
import tempfile
from time import perf_counter_ns

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"fastwrite"))
from guard import GuardedEncoder
from online import H,K,OnlineEncoder,R69,codec,encode_list,postings
from storage import source

MODES=("raw","tagged","answers_raw")


def data():
    original=codec.read(R69/"reachability/swe.json.gz")
    templates=[tuple((d,tuple(ps)) for _,d,ps in es) for _,es in sorted(original.items()) if es]
    streams=[]
    remaining=100_000
    for template in itertools.cycle(templates):
        cur=template[:remaining]
        streams.append(cur)
        remaining-=len(cur)
        if not remaining:
            break
    yield "repeated-swe",streams
    rng=random.Random(70075)
    simulated=[]
    for _ in range(128):
        seq=[]
        for t in range(128):
            start=20*((t//8)%2)
            seq.append((12,tuple(rng.sample(range(start,start+30),12))))
        simulated.append(seq)
    yield "topics",simulated


def rows(streams):
    for s,seq in enumerate(streams):
        for t,(d,ps) in enumerate(seq):
            yield s,t,d,ps


def build(path,streams,mode):
    db=sqlite3.connect(path)
    try:
        db.execute("PRAGMA page_size=4096")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("CREATE TABLE state(s INTEGER,t INTEGER,PRIMARY KEY(s,t)) WITHOUT ROWID")
        db.execute("CREATE TABLE body(s INTEGER,t INTEGER,b BLOB,PRIMARY KEY(s,t)) WITHOUT ROWID")
        writer=GuardedEncoder(True) if mode=="tagged" else OnlineEncoder(mode)
        number=marked=payload=prepare=write=0
        for batch in itertools.batched(rows(streams),128):
            a=perf_counter_ns()
            values=[(s,t,writer.append(s,t,d,ps)) for s,t,d,ps in batch]
            b=perf_counter_ns()
            with db:
                db.executemany("INSERT INTO state VALUES(?,?)",[(s,t) for s,t,_ in values])
                db.executemany("INSERT INTO body VALUES(?,?,?)",values)
            end=perf_counter_ns()
            prepare+=b-a
            write+=end-b
            number+=len(values)
            marked+=sum(blob.startswith(codec.TAG) for _,_,blob in values) if mode=="tagged" else 0
            payload+=sum(len(blob) for _,_,blob in values)
        pages=db.execute("PRAGMA page_count").fetchone()[0]
        assert pages*4096==path.stat().st_size
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
        digest=sha256()
        for (s,t,b),(sid,step,d,ps) in zip(db.execute("SELECT s,t,b FROM body ORDER BY s,t"),rows(streams),strict=True):
            raw=b[codec.offsets(b)[1]:] if mode=="tagged" else source(b,mode)
            assert s==sid and t==step and raw==encode_list((d,*ps))
            digest.update(len(raw).to_bytes(4,"big")+raw)
        return dict(events=number,sessions=len(streams),pages=pages,sqlite_bytes=pages*4096,payload_bytes=payload,
                    marked=marked if mode=="tagged" else None,raw_sha256=digest.hexdigest()),[prepare,write]
    finally:
        db.close()


def generate_queries(streams):
    rng=random.Random(70076)
    ends=list(itertools.accumulate(len(seq) for seq in streams))
    def one(j):
        i=rng.randrange(ends[-1])
        sid=bisect_right(ends,i)
        t=i-(ends[sid-1] if sid else 0)
        left=t-rng.randrange(min(H,t+1))
        event=streams[sid][t][1]
        p=None if j%2==0 else (rng.choice(event) if j%4==1 else -1)
        expected=tuple(sorted(postings(streams[sid][left:t+1],K)))
        return (sid,left,t,p),expected if p is None else p in expected
    return [one(j) for j in range(1024)],[one(j) for j in range(4096)]


def execute(connection,mode,queries,record):
    samples={"all":[],"point":[]}
    for q,gold in queries:
        start=perf_counter_ns()
        got=codec.lookup(connection,mode,q)
        elapsed=perf_counter_ns()-start
        assert got==gold,(mode,q,got,gold)
        if record:
            samples["all" if q[3] is None else "point"].append(elapsed)
    return samples


def measure(streams,folder,verify,stored):
    timings=stored if verify else {"build":{}}
    stats={}
    warm,requests=generate_queries(streams)
    for mode in MODES:
        stats[mode],wall=build(folder/(mode+".db"),streams,mode)
        if not verify:
            timings["build"][mode]=wall
        prep,sql=timings["build"][mode]
        stats[mode].update(encode_ms=round(prep/1e6,3),insert_commit_ms=round(sql/1e6,3))
    assert len({v["raw_sha256"] for v in stats.values()})==1
    for kib in (128,4096):
        label=f"cache_{kib}"
        if not verify:
            timings[label]={mode:{"all":[],"point":[]} for mode in MODES}
        with ExitStack() as stack:
            dbs={}
            for mode in MODES:
                db=sqlite3.connect(folder/(mode+".db"))
                stack.callback(db.close)
                db.execute("PRAGMA query_only=ON")
                db.execute(f"PRAGMA cache_size=-{kib}")
                db.execute("BEGIN")
                db.execute("SELECT t FROM state LIMIT 1").fetchone()
                dbs[mode]=db
                execute(db,mode,warm,False)
            for order in itertools.permutations(MODES) if not verify else [MODES]:
                for mode in order:
                    got=execute(dbs[mode],mode,requests,not verify)
                    if not verify:
                        for k,items in got.items():
                            timings[label][mode][k].extend(items)
        for mode,groups in timings[label].items():
            stats[mode][label]={}
            for k,items in groups.items():
                assert len(items)==6*2048
                sorted_ns=sorted(items)
                block_p95=[]
                for b in itertools.batched(items,2048):
                    block_p95.append(round(sorted(b)[(95*len(b)-1)//100]/1000,3))
                stats[mode][label][k]=dict(n=2048,p95_us=round(sorted_ns[(95*len(items)-1)//100]/1000,3),
                                           p50_us=round(median(items)/1000,3),block_p95_us=block_p95)
    return stats,timings


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    times=codec.read(HERE/"times.json.gz") if args.verify else {}
    output={}
    for label,streams in data():
        with tempfile.TemporaryDirectory(dir=HERE,prefix=".archive-") as work:
            output[label],times[label]=measure(streams,Path(work),args.verify,times.get(label))
        print(label,{m:(v["sqlite_bytes"],v["cache_128"]["all"]["p95_us"],v["payload_bytes"]) for m,v in output[label].items()},flush=True)
    codec.save(HERE/"results.json",output,args.verify)
    if not args.verify:
        codec.save(HERE/"times.json.gz",times,False)
        codec.save(HERE/"environment.json",dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version,
                                                architecture=platform.machine(),os=platform.system(),page_size=4096),False)
