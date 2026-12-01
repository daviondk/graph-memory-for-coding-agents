"""Measure real frontier RPC traffic and SQLite payload on pinned, observed read-only sessions."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing, nullcontext
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
sys.path.insert(0,str(ROUND/"frontier_cache"))
sys.path.insert(0,str(ROUND/"observed_git"))
from observed_replay import build
from block_store import BlockStore
from certificates import Client, POST
import frontier_rpc
from frontier_rpc import Cursor, best, endpoint, vint
from lazy_reader import Cache

PIN="d154d7ffba5f3bd81eb47da1b86ddcffa0acd7d20928febfb193b58a57373c6c"
MODES=["memo_frontier","per_partner","full_map","final_rank"]
CAPS=(64,256,1024,4096)


def read(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)


def encode(name,obj):
    data=(json.dumps(obj,sort_keys=True,indent=None if name.endswith(".gz") else 2)+"\n").encode()
    return gzip.compress(data,mtime=0) if name.endswith(".gz") else data


class FinalRank:
    """Static-only control: retain the exact ordered response after local tie breaking."""
    def __init__(self,cap):
        self.cache=Cache(cap)

    def query(self,f,tie,prior,remote):
        key=(POST,f)
        blob=self.cache.get(key)
        if blob is not None:
            cur=Cursor(blob)
            answer=[(cur.number(),cur.number()) for _ in range(cur.number())]
            cur.done()
            return answer,"local",b"",b""
        answer,req,res,_=remote(f,tie,prior)
        blob=vint(len(answer))+b"".join(vint(i)+vint(s) for i,s in answer)
        self.cache.put(key,blob)
        return answer,"absent",req,res


def query_plan(raw,ids,edges,freq):
    unknown={}
    seen=set()
    plan=[]
    prior=sorted(ids.values(),key=lambda i:(-freq[i],i))
    for row in raw["rows"]:
        path=row["path"]
        known=path in ids
        f=ids[path] if known else unknown.setdefault(path,len(ids)+len(unknown))
        scores=Counter(v for e in edges if f in e for v in e if v!=f)
        expected=sorted((i for i in ids.values() if i!=f),key=lambda i:(-scores[i],-freq[i],i))[:8]
        expected=[(k,scores[k]) for k in expected]
        assert expected==[(ids[name],v) for name,v in row["rank"]]
        assert (f in seen)==row["repeat"] and known==row["historical"]
        plan.append(dict(step=row["step"],anchor=f,known=known,supported=bool(scores),repeat=f in seen,rank=expected))
        seen.add(f)
    return plan,prior[:9]


def serve(dbfile,plan,prior,freq,cap,method,bypass):
    records=[]
    if method=="stateless":
        client=None
    elif method=="final_rank":
        client=FinalRank(cap)
    else:
        client=Client(cap,"invalidate" if method=="memo_frontier" else method)
    change=patch.object(frontier_rpc,"K",2**63) if method=="full_map" else nullcontext()
    with change,endpoint(dbfile) as (fetch, ledger, source):
        for row in plan:
            f=row["anchor"]
            if bypass and not row["known"]:
                rank,reason,req,response=best({},f,freq,prior),"known_missing",b"",b""
            elif client is None:
                rank,req,response,_=fetch(f,freq,prior)
                reason="stateless"
            else:
                rank,reason,req,response=client.query(f,freq,prior,fetch)
            assert rank==row["rank"],(rank,row["rank"])
            resident=client.cache.inventory()["packed"] if client is not None else 0
            assert resident<=cap
            records.append(dict(step=row["step"],anchor=f,reason=reason,resident=resident,
                                req=req.hex(),reply=response.hex(),rank=rank))
    tx,rx,totals=ledger.seal()
    work=iter(source)
    for row in records:
        if row["req"]:
            row["sql"]=next(work)
    assert next(work,None) is None
    assert totals.get("req",0)==sum(len(bytes.fromhex(r["req"])) for r in records)
    assert totals.get("reply",0)==sum(len(bytes.fromhex(r["reply"])) for r in records)
    return dict(records=records,tx=tx,rx=rx,peak=client.cache.peak if client is not None else 0)


def totals(runs):
    summary=defaultdict(Counter)
    for r in runs:
        k=f"{r['oracle_unknown']}/{r['cap']}/{r['method']}"
        dest=summary[k]
        dest["peak"]=max(dest["peak"],r["peak"])
        dest["sessions"]+=1
        for row in r["records"]:
            dest["checks"]+=1
            dest["calls"]+=int(bool(row["req"]))
            dest["local"]+=int(row["reason"]=="local")
            dest["known_missing"]+=int(row["reason"]=="known_missing")
            dest["request"]+=len(bytes.fromhex(row["req"]))
            dest["reply"]+=len(bytes.fromhex(row["reply"]))
            sql=row.get("sql",{})
            dest["posting_bytes"]+=sql.get("posting_bytes",0)
            dest["body_bytes"]+=sql.get("body_bytes",0)
    for dest in summary.values():
        dest["wire"]=dest["request"]+dest["reply"]
        dest["sqlite_blob"]=dest["posting_bytes"]+dest["body_bytes"]
    return dict(sorted(summary.items()))


def collect():
    assert sha256((HERE/"PROTOCOL.md").read_bytes()).hexdigest()==PIN
    old=ROUND/"observed_git"
    logs=read(old/"queries.json.gz")
    inputs=sorted({s["issue"] for s in logs})
    digests={n:sha256((old/n).read_bytes()).hexdigest() for n in
             ("queries.json.gz","results.json","sources.json",*(issue+".json.gz" for issue in inputs))}
    sources=read(old/"sources.json")
    runs,patterns=[],{}
    with TemporaryDirectory(dir=HERE) as tmp:
        for issue in inputs:
            source=read(old/(issue+".json.gz"))
            assert source["lock"]["head"]==sources["bases"][issue]
            path=Path(tmp)/(issue+".sqlite")
            with closing(BlockStore(path,"filelist",True)) as db:
                ids,edges,freq=build(source["rows"],db)
            for session in (s for s in logs if s["issue"]==issue):
                plan,prior=query_plan(session,ids,edges,freq)
                patterns[issue+"/"+session["actor"]]=plan
                for bypass in (False,True):
                    modes=[(0,"stateless"),*((c,m) for c in CAPS for m in MODES)]
                    for cap,method in modes:
                        row=serve(path,plan,prior,freq,cap,method,bypass)
                        runs.append(dict(issue=issue,actor=session["actor"],cap=cap,method=method,oracle_unknown=bypass,**row))
    old_totals=read(old/"results.json")["total"]["arms"]
    old_sql={k:{field:v[field] for field in ("posting","bodies","bytes","calls","peak")} for k,v in old_totals.items()}
    return {"runs.json.gz":runs,"results.json":dict(summary=totals(runs),patterns=patterns,old_file_graph_sqlite=old_sql,
            digests=digests,exact_checks=sum(len(r["records"]) for r in runs))}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    for name,val in collect().items():
        target=HERE/name
        if args.verify:
            assert target.read_bytes()==encode(name,val),name
        else:
            target.write_bytes(encode(name,val))
    print("PASS: physical loopback traffic, SQL payload, per-query ranks and serialized cache budgets")
