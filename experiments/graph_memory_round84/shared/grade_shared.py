"""Replay frozen routes against SQLite and independently decode every client image."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import sqlite3

import numpy as np

from engine import ARMS,after,packed,require,takewords,vb,write
from forecast_shared import (HERE,PANELS,STATUS,digest,image_step,load,projected,put,snapshot,sources)
from independent import decode_all

FUSED="""SELECT p FROM archive WHERE id=? AND EXISTS
         (SELECT 1 FROM posting WHERE source=archive.id AND target=?)"""


def pages(db):
    return db.execute("PRAGMA page_size").fetchone()[0]*db.execute("PRAGMA page_count").fetchone()[0]


def database():
    db=sqlite3.connect(":memory:")
    db.execute("PRAGMA page_size=4096")
    db.executescript("""CREATE TABLE archive(id INTEGER PRIMARY KEY,p BLOB NOT NULL);
        CREATE TABLE posting(source INTEGER,target INTEGER,PRIMARY KEY(source,target)) WITHOUT ROWID;""")
    return db


def replay(arm,source,frozen):
    prediction,historical_hash=frozen
    c=Counter(requests=0,sql_calls=0,wire_bytes=0,max_cache_bytes=0,final_cache_bytes=0,
              sources=0,archive_write_bytes=0,index_postings=0)
    history=[]
    image=b""
    trace=sha256()
    def inspect(new,step):
        nonlocal image
        image_step(trace,step,new,len(history),arm)
        if new!=image:
            c["image_replacements"]+=1
            c["rewrite_bytes"]+=len(new)
        image=new
        c["max_cache_bytes"]=max(c["max_cache_bytes"],len(image))
        require(arm=="FullRawUnlimited" or len(new)<=26*len(history),"prefix capacity")
        # This source oracle is solely an auditor, outside the byte-limited reader.
        rows=decode_all(arm,history,image)
        require(all(row is None or row==source[i][0] for i,row in enumerate(rows)),"all retained ordered rows")
    db=database()
    try:
        c["empty_page_bytes"]=pages(db)
        for i,((words,calls),(ws,wn,qs)) in enumerate(zip(source,prediction,strict=True)):
            db.execute("INSERT INTO archive VALUES (?,?)",(i,packed(words)))
            db.executemany("INSERT INTO posting VALUES (?,?)",((i,x) for x in words))
            c.update(sources=1,archive_write_bytes=len(packed(words)),index_postings=len(words),
                     modeled_index_key_bytes=15*len(words),queried_sources=bool(calls))
            new_image,note=write(arm,history,image,words)
            history.append(len(words))
            inspect(new_image,0)
            require(len(image)==ws and STATUS[wn]==note,"sealed write state")
            c["write_"+note]+=1
            if note=="accepted" and arm not in ("LatestRaw",):
                c["postings_of_permanently_local_at_write"]+=len(words)
            count_local=0
            for (seq,q),(fs,flocal,flen,fnote) in zip(calls,qs,strict=True):
                cached=decode_all(arm,history,image)[i]
                local=cached is not None
                c.update(requests=1,local_calls=local)
                if local:
                    answer=cached if q in cached else ()
                    count_local+=1
                    incoming,note=image,"unchanged"
                else:
                    sqlrow=db.execute(FUSED,(i,q)).fetchone()
                    c["sql_calls"]+=1
                    c["wire_bytes"]+=16
                    c["sql_rows" if sqlrow else "sql_no_row"]+=1
                    if sqlrow:
                        blob=sqlrow[0]
                        require(isinstance(blob,bytes),"SQLite returned BLOB")
                        answer,stop=takewords(blob,0,history[i])
                        require(stop==len(blob),"archive BLOB exact length")
                        c["returned_blob_bytes"]+=len(blob)
                        c["wire_bytes"]+=len(blob)
                    else:
                        answer=()
                    incoming,note=after(arm,history,i,image,answer)
                require(answer==(words if q in words else ()),"end-to-end exact output")
                c["member"]+=bool(answer)
                c["local_member"]+=local and bool(answer)
                if not local and bool(answer) and arm in ("RawFirstHit","InternFirstHit"):
                    c["materialize_"+note]+=1
                inspect(incoming,1)
                require((seq,int(local),len(image),note)==(fs,flocal,flen,STATUS[fnote]),"sealed route and state")
            c["sources_with_local_request"]+=count_local>0
            c["sources_with_all_requests_local"]+=bool(calls) and count_local==len(calls)
        c["final_cache_bytes"]=len(image)
        c["final_local_sources"]=sum(r is not None for r in decode_all(arm,history,image)) if history else 0
        c["final_budget"]=26*len(history)
        c["page_bytes"]=pages(db)
        nsql,npost=db.execute("SELECT COUNT(*),coalesce(sum(length(p)),0) FROM archive").fetchone()
        require(nsql==len(source) and npost==c["archive_write_bytes"] and
                db.execute("SELECT count(*) FROM posting").fetchone()[0]==c["index_postings"],"physical writes")
        require(trace.hexdigest()==historical_hash,"sealed entire byte trajectory")
        return dict(c)
    finally:
        db.close()


def compare(taskmap,a,b,metric):
    ds=[]
    projects=defaultdict(list)
    for tid,v in sorted(taskmap.items()):
        x,y=v["arms"][a],v["arms"][b]
        n=x["requests"]
        require(n==y["requests"],"paired denominator")
        if n:
            delta=(x.get(metric,0)-y.get(metric,0))/n
            ds.append(delta)
            projects[v["project"]].append(delta)
    if not ds:
        return dict(tasks=0)
    mat=np.array([(sum(xs),len(xs)) for _,xs in sorted(projects.items())])
    ids=np.random.default_rng(840523).integers(len(mat),size=(10000,len(mat)))
    sums=mat[ids].sum(axis=1)
    return dict(tasks=len(ds),projects=len(mat),average=float(np.mean(ds)),
                ci=np.quantile(sums[:,0]/sums[:,1],[.025,.975]).tolist(),lower=sum(d<0 for d in ds),
                higher=sum(d>0 for d in ds),tied=ds.count(0.0))


def grade(verify):
    frozen=load("seal.json")
    require(frozen["sources"]==sources() and all(digest(HERE/f)==h for f,h in frozen["files"].items()),"sealed files")
    forecasts=load("forecasts.json.gz")
    seen=set()
    result={}
    bytask={}
    for panel in PANELS:
        tasks={}
        native=Counter()
        for sid,task,project,rows in snapshot.sessions(panel):
            key=panel+"/"+sid
            require(key not in seen and task not in tasks,"unique session/task")
            seen.add(key)
            ft,fp,fa=forecasts[key]
            require((ft,fp)==(task,project),"sealed session")
            if panel.startswith("Cursor"):
                for row in rows:
                    used=sum(len(vb(x)) for x in row.words)
                    native.update(sources=1,actual_bytes=used,over26=used>26,
                                  requests=len(row.queries),requests_over26=len(row.queries)*(used>26))
                    native["max_actual_bytes"]=max(native["max_actual_bytes"],used)
            source=list(projected(panel,sid,rows))
            task_arms={arm:replay(arm,source,fa[arm]) for arm in ARMS}
            totals={(v["requests"],v.get("member",0),v["archive_write_bytes"],v["index_postings"],v["page_bytes"])
                    for v in task_arms.values()}
            require(len(totals)==1,"shared workload and immutable index")
            tasks[task]=dict(project=project,arms=task_arms)
        bytask[panel]=tasks
        armstats={}
        for a in ARMS:
            allrows=[v["arms"][a] for v in tasks.values()]
            table=Counter()
            for rec in allrows:
                table.update(rec)
            table["max_cache_bytes"]=max((r["max_cache_bytes"] for r in allrows),default=0)
            active=[r for r in allrows if r["requests"]]
            armstats[a]=dict(total=dict(table),tasks=len(allrows),tasks_with_queries=len(active),
                mean_sql_per_request=float(np.mean([r["sql_calls"]/r["requests"] for r in active])),
                mean_wire_bytes_per_request=float(np.mean([r["wire_bytes"]/r["requests"] for r in active])))
        pairs={arm:{m:compare(tasks,"InternWrite",arm,m) for m in ("sql_calls","wire_bytes")} for arm in ARMS[1:]}
        result[panel]=dict(arms=armstats,intern_write_minus=pairs,native_dense_free_diagnostic=dict(native))
        print(panel,pairs["RawWrite"]["sql_calls"])
    require(seen==set(forecasts),"all frozen sessions")
    put("results.json",dict(sqlite_version=sqlite3.sqlite_version,panels=result,
                            independent_parser_sha256=digest(HERE/"independent.py")),verify)
    put("task-counts.json.gz",bytask,verify)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    grade(cli.parse_args().verify)
