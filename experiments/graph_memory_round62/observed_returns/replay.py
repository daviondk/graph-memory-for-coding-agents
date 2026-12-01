"""Observed Sphinx task windows with a counterfactual persistent per-release reader."""
import argparse
from collections import Counter,defaultdict,deque
from contextlib import closing
import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ancestry import HASH,HERE,OLD,check,read,store
sys.path.insert(0,str(HERE.parent/"point_refill"))
from point import Partial,endpoint,frontier_rpc,FRONTIER,decode,frame,vint,best,POST
from run_buffer import BlockStore
from lazy_reader import Cache

CAPS=(1024,4096)
METHODS=("memo","frontier","threats")
WIDTH=12


class Memo:
    def __init__(self,cap):
        self.cache=Cache(cap)

    def update(self,files):
        for f in files:
            if (POST,f) in self.cache.items:
                self.cache.drop((POST,f))

    def query(self,f,tie,prior,exchange):
        blob=self.cache.get((POST,f))
        if blob is not None:
            scores,_=decode(frame(b"\0"+blob))
            return best(scores,f,tie,prior),"local",b"",b""
        req=frame(bytes([FRONTIER])+vint(f+1))
        reply=exchange(req)
        scores,_=decode(reply)
        self.cache.put((POST,f),reply[5:])
        return best(scores,f,tie,prior),"miss",req,reply


def input_sources():
    paths=[OLD/"queries.json.gz",OLD/"sources.json",HERE/"ancestry.json.gz"]
    paths.extend(OLD/(i+".json.gz") for i in read(OLD/"sources.json")["bases"])
    return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def run_chain(path,sessions,arcs,method,cap,first):
    ids={}
    recent=deque(maxlen=32)
    edges=[]
    ninc=Counter()
    last={}
    reader=Memo(cap) if method=="memo" else Partial(cap,method,WIDTH)
    output=[]
    milestones=[]
    with closing(BlockStore(path,"filelist",True)) as db:
        def update(sha,names,notify):
            members=tuple(ids.setdefault(s,len(ids)) for s in names)
            recent.append(members)
            if 2<=len(members)<=64:
                j=len(edges)
                assert db.append(j,sha,members)
                edges.append(members)
                ninc.update(members)
                if notify:
                    reader.update(members)
        for sha,paths in first:
            update(sha,paths,False)
        with endpoint(path) as (exchange,ledger,sql):
            for number,session in enumerate(sessions):
                issue=session["issue"]
                exposure={}
                if number:
                    before={f:ninc[f] for kind,f in reader.cache.items if kind==POST and ninc[f]>0}
                    arc=arcs[number-1]
                    assert arc["target"]==issue and arc["source"]==sessions[number-1]["issue"]
                    for _,sha,_,_,names in arc["rows"]:
                        update(sha,names,True)
                    kept={f for f in before if (POST,f) in reader.cache.items}
                    changed={f for f in before if ninc[f]>before[f]}
                    exposure=dict(positive_at_start=len(before),kept_after_writes=len(kept),
                                  touched=len(changed),kept_after_anchor_write=len(kept & changed))
                freq=Counter(f for row in recent for f in row)
                candidates=sorted(ids.values(),key=lambda i:(-freq[i],i))
                milestones.append(dict(issue=issue,edge_count=len(edges),historical_paths=len(ids),exposure=exposure))
                for position,row in enumerate(session["rows"]):
                    name=row["path"]
                    f=ids.get(name,-1)
                    scores=Counter(other for edge in edges if f in edge for other in edge if other!=f)
                    expected=sorted((i for i in ids.values() if i!=f),key=lambda i:(-scores[i],-freq[i],i))[:8]
                    gold=[(i,scores[i]) for i in expected]
                    past=last.get(name)
                    touched=bool(past and ninc[f]>past["incidence"])
                    older=bool(past and past["prefix"]<len(edges))
                    opportunity=bool(older and past["positive"] and scores)
                    retained=f>=0 and (POST,f) in reader.cache.items
                    survive=opportunity and retained
                    if f<0:
                        ranked,reason,req,res=best({},f,freq,candidates[:9]),"known_missing",b"",b""
                    else:
                        ranked,reason,req,res=reader.query(f,freq,candidates[:9],exchange)
                    assert gold==ranked and reader.cache.size<=cap
                    output.append(dict(issue=issue,step=row["step"],path=name,anchor=f,
                                       prefix=len(edges),issue_first=int(position==0),
                                       positive=bool(scores),historical=f>=0,previous=past,
                                       post_write_opportunity=opportunity,anchor_written=opportunity and touched,
                                       survived=survive,survived_anchor=survive and touched,
                                       retained=retained,reason=reason,req=req.hex(),reply=res.hex(),
                                       bytes=len(req)+len(res),rank=ranked,resident=reader.cache.size))
                    last[name]=dict(issue=issue,prefix=len(edges),positive=bool(scores),incidence=ninc[f])
        tx,rx,wire=ledger.seal()
        costs=iter(sql)
        for r in output:
            if r["req"]:
                r["sql"]=next(costs)
        assert next(costs,None) is None
        assert wire["req"]+wire["reply"]==sum(r["bytes"] for r in output)
    return dict(rows=output,stages=milestones,peak=reader.cache.peak,tx=tx,rx=rx)


def summarize(raw):
    by={}
    pooled=defaultdict(Counter)
    for k,c in raw["runs"].items():
        cap,method,actor=k.split("/",2)
        stats=Counter()
        for stage in c["stages"]:
            stats.update(stage["exposure"])
        names=set()
        across=Counter()
        for row in c["rows"]:
            stats.update(queries=1,wire=row["bytes"],rpc=int(bool(row["req"])),positive=int(row["positive"]),
                         opportunities=int(row["post_write_opportunity"]),anchor_opportunities=int(row["anchor_written"]),
                         survived=int(row["survived"]),survived_anchor=int(row["survived_anchor"]))
            stats[row["reason"]]+=1
            if row["survived"]:
                names.add(row["path"])
            if row["issue_first"]:
                across.update(first_query=int(row["survived"]))
            if (prev:=row["previous"]) and prev["issue"]!=row["issue"]:
                across["cross_task_same_path"]+=1
                across["cross_task_positive_path"]+=int(prev["positive"] and row["positive"])
            sql=row.get("sql",{})
            stats.update(sql_bytes=sql.get("posting_bytes",0)+sql.get("body_bytes",0))
        by[k]=dict(stats,peak=c["peak"],surviving_paths=sorted(names),**across)
        pooled[cap+"/"+method].update(stats)
        pooled[cap+"/"+method].update(across)
    return dict(by_release=by,pooled=pooled)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    chains=read(HERE/"ancestry.json.gz")
    check(chains)
    snapshots=read(OLD/"queries.json.gz")
    fp=HERE/"runs.json.gz"
    pins=read(OLD/"sources.json")["bases"]
    order=chains["order"]
    if not args.verify:
        raw=dict(protocol=HASH,sources=input_sources(),runs={})
        with TemporaryDirectory(dir=HERE) as tmp,patch.object(frontier_rpc,"K",WIDTH):
            p=Path(tmp)/"source.sqlite"
            initial=read(OLD/(order[0]+".json.gz"))
            assert initial["rows"][-1][0]==pins[order[0]]
            for actor in sorted({s["actor"] for s in snapshots}):
                by_issue={s["issue"]:s for s in snapshots if s["actor"]==actor}
                for cap in CAPS:
                    for m in METHODS:
                        raw["runs"][f"{cap}/{m}/{actor}"]=run_chain(p,[by_issue[i] for i in order],
                                chains["arcs"],m,cap,initial["rows"])
                        p.unlink()
        store(fp,raw)
    raw=read(fp)
    assert raw["protocol"]==HASH and raw["sources"]==input_sources()
    # Both caps and all arms must see the exact originally observed file/step sequence.
    for key,c in raw["runs"].items():
        actor=key.split("/",2)[-1]
        selected={s["issue"]:s for s in snapshots if s["actor"]==actor}
        expected=[(issue,r["step"],r["path"]) for issue in order for r in selected[issue]["rows"]]
        assert [(r["issue"],r["step"],r["path"]) for r in c["rows"]]==expected
        canonical=raw["runs"]["1024/frontier/"+actor]
        assert [r["rank"] for r in c["rows"]]==[r["rank"] for r in canonical["rows"]]
        tx,rx=hashlib.sha256(),hashlib.sha256()
        for r in c["rows"]:
            tx.update(bytes.fromhex(r["req"]))
            rx.update(bytes.fromhex(r["reply"]))
        assert [tx.hexdigest(),rx.hexdigest()]==[c["tx"],c["rx"]]
    result=summarize(raw)
    if args.verify:
        assert read(HERE/"results.json")==result
    else:
        store(HERE/"results.json",result)
    print(result["pooled"])


if __name__=="__main__":
    main()
