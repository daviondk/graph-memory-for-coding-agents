"""Independent byte and rank replay plus the four matched physical DB runs."""
from collections import Counter, defaultdict
from contextlib import ExitStack, closing
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
import tempfile
from time import perf_counter_ns

from cover import HERE, PLANS, build, fetch, inspect, open_read, pack, stored
from study import load, q95


def json_bytes(x):
    return (json.dumps(x,sort_keys=True,separators=(",",":"))+"\n").encode()


def rank(rows):
    # Compute both scores and the chronological tie locally, directly in rational arithmetic.
    main = defaultdict(Fraction)
    full = defaultdict(Fraction)
    last = {}
    for age,row in enumerate(rows):
        for pos,f in enumerate(row):
            main[f] += Fraction(1, (1 << age) * len(row))
            full[f] += Fraction(1,len(row))
            last.setdefault(f,(age,pos))
    return sorted(main,key=lambda f: (-main[f],-full[f],last[f],f))


def save(name, value, check):
    path=HERE/name
    data=json_bytes(value)
    if check:
        original=path.read_bytes()
        assert (gzip.decompress(original) if name.endswith(".gz") else original)==data,name
    else:
        path.write_bytes(gzip.compress(data,mtime=0) if name.endswith(".gz") else data)


class ObservedRow:
    def __init__(self, value, evidence):
        self.cursor=value
        self.evidence=evidence

    def fetchone(self):
        row=self.cursor.fetchone()
        self.evidence.append(row)
        return row


class ObservedSQL:
    def __init__(self, db):
        self.db=db
        self.values=[]

    def execute(self, query, args):
        return ObservedRow(self.db.execute(query,args),self.values)


def verify_all(records,dbs):
    counts={p:Counter() for p in PLANS}
    rows=[]
    for op,(panel,key,history,_,official) in enumerate(records,1):
        wanted=tuple(rank(list(reversed(history)))[:1])
        out={}
        for p, db in dbs.items():
            tracer=ObservedSQL(db)
            assert fetch(tracer,op,p)==wanted
            assert len(tracer.values)==1
            values=tracer.values[0]
            assert all(v is None or isinstance(v,bytes) for v in values)
            sizes=[None if v is None else len(v) for v in values]
            snap=pack(history)
            singleton=len(history[-1])==1 if history else False
            if p=="baseline":
                assert values==(snap,)
            elif p=="answer":
                assert values==((wanted[0].to_bytes(snap[1],"little") if wanted else None),)
            elif singleton:
                assert values==(history[-1][0].to_bytes(snap[1],"little"),None)
            else:
                assert values==(None,snap)
            node=counts[p]
            node["values"]+=sum(v is not None for v in sizes)
            node["nulls"]+=sum(v is None for v in sizes)
            node["bytes"]+=sum(v or 0 for v in sizes)
            node["hint_or_answer_bytes"]+=(sizes[0] or 0) if p!="baseline" else 0
            node["empty_history"]+=not history
            node["full_payload_returns"]+=int(p=="baseline" or (p!="answer" and sizes[-1] is not None))
            out[p]=sizes
        rows.append(dict(op=op,panel=panel,key=key,official=official,top=wanted,sizes=out))
    return counts,rows


def build_orders():
    rng=random.Random(73131)
    for rep in range(6):
        order=list(PLANS)
        rng.shuffle(order)
        for plan in order:
            yield rep,plan


def read_orders(n):
    rng=random.Random(73132)
    order=[(op,p) for op in range(1,n+1) for p in range(len(PLANS))]
    for rep in range(6):
        rng.shuffle(order)
        for op,idx in order:
            yield rep,op,idx


def evaluate(records, raw_read, raw_write):
    observations=defaultdict(list)
    for _,op,idx,ns in raw_read:
        observations[(op,idx)].append(ns)
    write=defaultdict(list)
    for _,p,total,prep in raw_write:
        write[p].append((total/1e6,prep/1e6))
    result={}
    waves=sorted({rec[0] for rec in records})
    for subset in ["all",*waves]:
        ops=[op for op,rec in enumerate(records,1) if subset=="all" or rec[0]==subset]
        for idx,plan in enumerate(PLANS):
            vals=[median(observations[(op,idx)])/1000 for op in ops]
            assert all(len(observations[(op,idx)])==5 for op in ops)
            result[f"{subset}/{plan}"]=dict(n=len(ops), p50_us=round(median(vals),3),p95_us=round(q95(vals),3),
                                            panel_ms=round(sum(vals)/1000,6))
    writes={}
    for p,runs in write.items():
        total,prep=zip(*runs)
        writes[p]=dict(build_ms=round(median(total),4),prep_ms=round(median(prep),4),
                       min_ms=round(min(total),4),max_ms=round(max(total),4))
    trade={}
    for i,base in enumerate(PLANS):
        for other in PLANS[i+1:]:
            b=writes[other]["build_ms"]-writes[base]["build_ms"]
            r=result["all/"+base]["panel_ms"]-result["all/"+other]["panel_ms"]
            d=[y[0]-x[0] for x,y in zip(write[base],write[other])]
            trade[base+"/"+other]=dict(extra_build_ms=round(b,5),saved_panel_ms=round(r,5),
                                       builds_slower=sum(x>0 for x in d),pairs=len(d),
                                       positive_crossing_panels=round(b/r,4) if b>0 and r>0 else None)
    return dict(read=result,write=writes,tradeoff=trade)


def run(verify):
    records=load()
    unique=list(dict.fromkeys((panel,key[0],pack(hist)) for panel,key,hist,_,_ in records))
    encoded=[identity[-1] for identity in unique]
    raw_write=[];raw_read=[]
    if verify:
        raw_write,raw_read=(json.loads(gzip.decompress((HERE/name).read_bytes())) for name in ("writes.json.gz","reads.json.gz"))
        assert [x[:2] for x in raw_write]==[[n,p] for n,p in build_orders() if n]
        assert [x[:3] for x in raw_read]==[[n,i,p] for n,i,p in read_orders(len(records)) if n]
        assert all(min(i[2:])>0 for i in raw_write) and all(i[-1]>0 for i in raw_read)
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".cover-") as directory:
        root=Path(directory)
        paths={}
        for rep,plan in build_orders():
            if verify and rep!=5:
                continue
            path=root/f"{rep}-{plan}.sqlite"
            begin=perf_counter_ns()
            build(path,records,plan)
            dt=perf_counter_ns()-begin
            t=perf_counter_ns()
            output=[stored(plan,d) for d in encoded]
            prep=perf_counter_ns()-t
            del output
            if rep and not verify:
                raw_write.append([rep,plan,dt,prep])
            paths[plan]=path
        if not verify:
            save("writes.json.gz",raw_write,False)
        with ExitStack() as stack:
            dbs={p:stack.enter_context(closing(open_read(paths[p]))) for p in PLANS}
            archive={p:inspect(paths[p],dbs[p],p) for p in PLANS}
            counts,logical=verify_all(records,dbs)
            save("logical.json.gz",logical,verify)
            before={p:sha256(f.read_bytes()).digest() for p,f in paths.items()}
            if not verify:
                for rep,op,idx in read_orders(len(records)):
                    p=PLANS[idx]; db=dbs[p]
                    t=perf_counter_ns()
                    val=fetch(db,op,p)
                    ns=perf_counter_ns()-t
                    assert val==records[op-1][3][:1]
                    if rep:raw_read.append([rep,op,idx,ns])
                save("reads.json.gz",raw_read,False)
            assert all(before[p]==sha256(f.read_bytes()).digest() for p,f in paths.items())
    data=evaluate(records,raw_read,raw_write)
    data.update(archive=archive,wire=counts,read_calls=len(raw_read),build_calls=len(raw_write),
                checked_values=len(records)*len(PLANS),official_targets=sum(rec[-1] for rec in records),
                input_digest=sha256(json_bytes(logical)).hexdigest())
    save("results.json",data,verify)
    if not verify:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu=winreg.QueryValueEx(key,"ProcessorNameString")[0].strip()
        save("environment.json",dict(os=platform.platform(),cpu=cpu,sqlite=sqlite3.sqlite_version,
             python=platform.python_version(),timing="hot non-dedicated host",read_seed=73132,build_seed=73131),False)
    for p in PLANS:
        print(p,archive[p],dict(counts[p]),data["read"]["all/"+p],data["write"][p])
    print("tradeoffs",data["tradeoff"])


if __name__=="__main__":
    import sys
    run("--verify" in sys.argv)

