"""Replay each withdrawal in the public bank and measure exact storage and failures."""
import argparse
from collections import Counter
from functools import lru_cache
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import tempfile
from time import perf_counter_ns

from solve import all_answers, keep_paths, solve, total_edges

HERE=Path(__file__).resolve().parent
DATA=HERE.parent/"event_retraction"
METHODS=("full","event_head","observed_win","winner_union","minimum","materialized")


def load(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def write(path,obj,verify):
    raw=(json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(",",":"))+"\n").encode()
    if verify:
        assert json.loads(raw)==load(path),path
    else:
        path.write_bytes(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


def put_uint(buffer,x):
    assert x>=0
    while x>=128:
        buffer.append((x&127)|128)
        x>>=7
    buffer.append(x)


def get_uint(data,i):
    v=shift=0
    while True:
        t=data[i]
        i+=1
        v|=(t&127)<<shift
        if t<128:
            return v,i
        shift+=7


def pack(groups):
    data=bytearray()
    for group in groups:
        put_uint(data,len(group))
        for p in group:
            put_uint(data,p)
    return bytes(data)


def unpack(blob):
    i=0
    result=[]
    while i<len(blob):
        length,i=get_uint(blob,i)
        group=[]
        for _ in range(length):
            p,i=get_uint(blob,i)
            group.append(p)
        result.append(tuple(group))
    return tuple(result)


def ordered(pool,keep,search,imports):
    depth=min(pool,3)
    head=list(range(1,min(keep,depth)+1))
    take=min(2,depth-len(head))
    moves=list(dict.fromkeys((*search,*imports)))[:take]
    out=head+moves
    pos=keep+1
    while len(out)<depth:
        if pos not in moves:
            out.append(pos)
        pos+=1
    return tuple(out)


@lru_cache(maxsize=16384)
def policies(events,r):
    expected=all_answers(events,r)
    union={p for rank in expected for p in rank}
    solved=solve(events,r)
    banks={"full":events,"event_head":tuple((n,paths[:r]) for n,paths in events),
           "observed_win":keep_paths(events,set(expected[-1])),"winner_union":keep_paths(events,union),
           "minimum":solved.events,"materialized":expected}
    return expected,banks,solved


def build_storage(path,rows):
    db=sqlite3.connect(path)
    db.execute("PRAGMA page_size=4096")
    db.execute("CREATE TABLE history(traj INTEGER, t INTEGER, source INTEGER, pool INTEGER, keep INTEGER, "
               "imports BLOB, events BLOB, payload BLOB, PRIMARY KEY(traj,t)) WITHOUT ROWID")
    db.executemany("INSERT INTO history VALUES(?,?,?,?,?,?,?,?)",rows)
    db.commit()
    assert db.execute("SELECT COUNT(*) FROM history").fetchone()[0]==len(rows)
    contents=db.execute("SELECT * FROM history ORDER BY traj,t").fetchall()
    assert contents==rows
    db.close()
    return path.stat().st_size


def replay(bank,which,storage_dir):
    methods={m:Counter() for m in METHODS}
    sizes={m:[] for m in METHODS}
    compact={}
    cases=Counter()
    limit={"peak_nodes":0,"max_union":0}
    caches_before=policies.cache_info()
    for traj,(trace,steps) in enumerate(sorted(bank.items())):
        previous=None
        last_step=-1
        for seq in steps:
            t,source,pool,keep,imports=seq[:5]
            assert t>last_step
            last_step=t
            active=seq[which]
            ids=tuple(e[0] for e in active)
            assert len(ids)==len(set(ids)) and len(ids)<=3
            events=tuple((d,tuple(ps)) for _,d,ps in active)
            assert all(len(ps)==len(set(ps)) and 0<len_<=20 and len(ps)<=len_ for len_,ps in events)
            r=min(2,max(0,min(3,pool)-keep))
            answers,banks,solution=policies(events,r)
            source_key=(source,pool,keep,tuple(imports),ids,events)
            new_source=source_key!=previous
            metadata=pack(tuple((e,d) for e,(d,_) in zip(ids,events,strict=True)))
            base_blob=pack((imports,))
            cases["states"]+=1
            cases["active"]+=bool(events)
            cases["two_or_more"]+=len(events)>=2
            cases["overlap"]+=len({p for _,ps in events for p in ps})<total_edges(events)
            cases["states_with_nonempty_answer"]+=any(answers)
            cases["exact"]+=solution.exact
            cases["versions"]+=new_source
            cases["assignments"]+=solution.visited
            limit["peak_nodes"]=max(limit["peak_nodes"],solution.visited)
            limit["max_union"]=max(limit["max_union"],solution.addresses)
            assert solution.exact or solution.lower<=solution.upper
            edits=0
            for m,encoded in banks.items():
                scores=encoded if m=="materialized" else all_answers(encoded,r)
                entries=sum(map(len,scores)) if m=="materialized" else total_edges(encoded)
                meters=methods[m]
                meters["effective_slots_all_states"]+=entries
                meters["query_masks"]+=len(answers)
                errors=sum(x!=y for x,y in zip(scores,answers,strict=True))
                wrong=False
                for a,b in zip(scores,answers,strict=True):
                    for imp in ((),imports):
                        miss=ordered(pool,keep,a,imp)!=ordered(pool,keep,b,imp)
                        meters["incorrect_top3"]+=miss
                        wrong|=miss
                meters["incorrect_search"]+=errors
                meters["states_incorrect_search"]+=bool(errors)
                meters["states_incorrect_top3"]+=wrong
                if m in ("full","winner_union","minimum","materialized"):
                    assert errors==0
                if new_source:
                    groups=encoded if m=="materialized" else tuple(ps for _,ps in encoded)
                    blob=pack(groups)
                    decoded=unpack(blob)
                    assert decoded==groups
                    if m!="materialized":
                        assert all_answers(tuple((d,ps) for (d,_),ps in zip(events,decoded,strict=True)),r)==scores
                    sizes[m].append((traj,t,source,pool,keep,base_blob,metadata,blob))
                    meters["stored_slots"]+=entries
                    meters["stored_bytes_payload"]+=len(blob)
                    meters["stored_bytes_common"]+=len(metadata)+len(base_blob)
                if m=="minimum":
                    edits=encoded
            if new_source:
                compact[f"{trace}/{t}"]=[r,active,[[d,list(ps)] for d,ps in edits],
                                         solution.lower,solution.upper,int(solution.exact)]
            previous=source_key
    for m in METHODS:
        rows=sizes[m]
        assert len(rows)==cases["versions"]
        methods[m]["sqlite_bytes"]=build_storage(storage_dir/(m+".sqlite"),rows)
        packed=bytearray()
        for traj,t,source,pool,h,base,meta,payload in rows:
            for v in (traj,t,source,pool,h):
                put_uint(packed,v)
            for blob in (base,meta,payload):
                put_uint(packed,len(blob))
                packed.extend(blob)
        methods[m]["framed_bytes"]=len(packed)
        methods[m]["gzip9_framed_bytes"]=len(gzip.compress(bytes(packed),compresslevel=9,mtime=0))
    return dict(counts=dict(cases),limits=limit,methods={m:dict(v) for m,v in methods.items()},
                unique_problems=policies.cache_info().misses-caches_before.misses),compact


def execute(verify,source_path,output):
    bank=load(source_path)
    output.mkdir(exist_ok=True)
    results={}
    records={}
    timings={}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".incidence-") as directory:
        for i,name in ((5,"fresh"),(6,"retained")):
            policies.cache_clear()
            sub=Path(directory)/name
            sub.mkdir()
            start=perf_counter_ns()
            results[name],records[name]=replay(bank,i,sub)
            timings[name]=(perf_counter_ns()-start)/1e6
    inputs=sha256(source_path.read_bytes()).hexdigest()
    write(output/"results.json",dict(source_sha256=inputs,panels=results),verify)
    write(output/"records.json.gz",records,verify)
    if not verify:
        write(output/"timings.json",dict(panel_with_all_methods_and_checks_ms=timings),False)
    print("Counterfactual masks and stored archives checked.",source_path.name)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bank",type=Path,default=DATA/"bank.json.gz")
    p.add_argument("--out",type=Path,default=HERE)
    p.add_argument("--verify",action="store_true")
    args=p.parse_args()
    execute(args.verify,args.bank,args.out)
