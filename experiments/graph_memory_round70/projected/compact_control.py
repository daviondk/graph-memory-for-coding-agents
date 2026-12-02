"""Post hoc control: three lossless one-cursor archives on the same published query schedule."""
import argparse
import importlib.util
import sqlite3
import tempfile
from pathlib import Path
from time import perf_counter_ns

from base import DATASETS, EXP, HERE, K, classes, closure, decode, extensions, inventory, oracle, ordering, read, save, windows
from run import oracle_class,quantile

origin=EXP/"graph_memory_round69/codec/bench.py"
spec=importlib.util.spec_from_file_location("published_tagged_codec",origin)
codec=importlib.util.module_from_spec(spec)
spec.loader.exec_module(codec)
MODES=("raw","on_read","tagged")


def build(path,bank,meta,tagged):
    streams=[[(d,ps) for t,d,ps in seq] for _,seq in sorted(bank.items())]
    start=perf_counter_ns()
    _,rows=codec.prepare(streams,"exceptions" if tagged else "raw")
    if tagged:
        rows=[(s,t,codec.pack(b)) for s,t,b in rows]
    mapping={s:i for i,s in enumerate(sorted(bank))}
    seqs=[seq for sid,seq in sorted(bank.items())]
    prepared=[(s,t,seqs[s][t][0],b) for s,t,b in rows]
    now=perf_counter_ns()
    db=sqlite3.connect(path)
    db.execute("PRAGMA page_size=4096")
    db.execute("PRAGMA journal_mode=DELETE")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE stream(id INTEGER PRIMARY KEY,name TEXT NOT NULL)")
    db.execute("CREATE TABLE window(id INTEGER PRIMARY KEY,stream INTEGER NOT NULL,start INTEGER NOT NULL,n INTEGER NOT NULL)")
    db.execute("CREATE TABLE body(s INTEGER,t INTEGER,stamp INTEGER NOT NULL,b BLOB NOT NULL,PRIMARY KEY(s,t)) WITHOUT ROWID")
    db.executemany("INSERT INTO stream VALUES(?,?)",[(i,s) for s,i in mapping.items()])
    db.executemany("INSERT INTO window VALUES(?,?,?,?)",[(w,mapping[s],lo,len(es)) for w,s,lo,es in meta])
    db.executemany("INSERT INTO body VALUES(?,?,?,?)",prepared)
    db.commit()
    assert db.execute("PRAGMA quick_check").fetchone()==("ok",)
    db.close()
    return dict(prep_ms=(now-start)/1e6,sqlite_build_and_check_ms=(perf_counter_ns()-now)/1e6,
                bytes=path.stat().st_size,blob_bytes=sum(len(b) for _,_,b in rows),
                marked=sum(b.startswith(codec.TAG) for _,_,b in rows))


class Compact:
    def __init__(self,path,mode):
        self.mode=mode
        self.db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
        self.db.execute("PRAGMA query_only=ON")
        self.db.execute("BEGIN")

    def get(self,wid,point=None):
        s,l,n=self.db.execute("SELECT stream,start,n FROM window WHERE id=?",(wid,)).fetchone()
        sql="SELECT t,stamp,b FROM body WHERE s=? AND t>=? AND t<?"
        args=(s,l,l+n)
        if self.mode=="raw" and point is not None:
            sql+=" AND ((? >> (t-?)) & 1)=1"
            args+=(point,l)
        rows=self.db.execute(sql+" ORDER BY t",args)
        full,keep=[],set()
        for t,stamp,blob in rows:
            start,end=codec.offsets(blob) if self.mode=="tagged" else (0,0)
            den,*paths=decode(blob[end:])
            assert den==len(paths)
            full.append((stamp,den,tuple(enumerate(paths))))
            if self.mode=="tagged":
                keep.update(paths[:K])
                while start<end:
                    p,start=codec.get_at(blob,start)
                    lag,start=codec.get_at(blob,start)
                    if t-lag>=l:keep.add(p)
        if self.mode=="on_read":
            keep=closure([(d,tuple(p for i,p in row)) for _,d,row in full],K)
        if self.mode=="raw":return full,full
        slim=[(t,d,[(i,p) for i,p in row if p in keep]) for t,d,row in full]
        return full,slim

    def top(self,wid,mask):
        _,es=self.get(wid,point=mask)
        return ordering(es,(1<<len(es))-1 if self.mode=="raw" else mask)

    def classify(self,wid,m):
        full,es=self.get(wid)
        return classes((ordering(es,s) for s in extensions(len(es),m)),inventory(full),m)


def panel(name,parent,checks_only):
    bank=read(DATASETS[name])
    cases=windows(bank)
    schedule=read(HERE/"times.json.gz")[name]
    sizes={m:build(parent/(m+".db"),bank,cases,m=="tagged") for m in ("raw","tagged")}
    views={m:Compact(parent/(("raw" if m=="on_read" else m)+".db"),m) for m in MODES}
    try:
        for wid,sid,lo,es in cases:
            native=[oracle(es,s) for s in range(1<<len(es))]
            s,l,n=views["tagged"].db.execute("SELECT stream,start,n FROM window WHERE id=?",(wid,)).fetchone()
            cells=set(codec.lookup(views["tagged"].db,"tagged",(s,l,l+n-1,None)))
            assert cells==set().union(*(set(top) for top in native))
            for key,view in views.items():
                full,reduced=view.get(wid)
                assert [(t,d,tuple(pairs)) for t,d,pairs in full]==[(t,d,tuple(pairs)) for t,d,pairs in es]
                if key!="raw":assert set(inventory(reduced))==cells
            for m,expected in enumerate(native):
                required=oracle_class(es,native,m)
                for view in views.values():
                    assert view.top(wid,m)==expected and view.classify(wid,m)==required
        if checks_only:return None,None
        raw={}
        for query in ("top","classify"):
            order=schedule[query]["order"]
            samples={m:[] for m in MODES}
            for turn in range(6):
                modes=MODES[turn%3:]+MODES[:turn%3]
                if turn>=3:modes=modes[::-1]
                for m in modes:
                    fn=getattr(views[m],query)
                    run=[]
                    for w,a in order:
                        t=perf_counter_ns()
                        result=fn(w,a)
                        run.append(perf_counter_ns()-t)
                    samples[m].append(run)
            raw[query]={"order":order,"ns_by_round":samples}
        metrics={q:{m:{"p50_us":quantile(sum(rs,[]),.5),"p95_us":quantile(sum(rs,[]),.95),
                       "round_p95_us":[quantile(r,.95) for r in rs]} for m,rs in a["ns_by_round"].items()}
                 for q,a in raw.items()}
        return dict(build=sizes,warm=metrics),raw
    finally:
        for view in views.values():view.db.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check",action="store_true")
    args=cli.parse_args()
    outcomes,times={},{}
    for panel_name in DATASETS:
        with tempfile.TemporaryDirectory(prefix="codec-scratch-",dir=HERE) as folder:
            outcomes[panel_name],times[panel_name]=panel(panel_name,Path(folder),args.check)
        print("Verified",panel_name,flush=True)
    if not args.check:
        save(HERE/"packed-results.json",outcomes)
        save(HERE/"packed-times.json.gz",times)
