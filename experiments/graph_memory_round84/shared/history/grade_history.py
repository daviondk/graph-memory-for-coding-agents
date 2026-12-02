"""Join a pooled exact client cache with one server-side SQL range over the growing archive."""
import argparse
from collections import Counter,defaultdict
from hashlib import sha256
import sqlite3

import numpy as np

from freeze_history import ARMS,HERE,OLD,Client,decode_all,get,put,require,sh,sources,upstream,write
from engine import packed,takewords

SELECT_BASE="""SELECT p.s,coalesce(p.r,a.data) FROM posting p
LEFT JOIN archive a ON a.s=p.s AND p.r IS NULL WHERE p.q=?"""
ALL=SELECT_BASE+" ORDER BY p.s"
LATEST=SELECT_BASE+" AND p.s<(SELECT stop FROM limits) ORDER BY p.s"


class Server:
    def __init__(self):
        self.db=sqlite3.connect(":memory:")
        self.db.executescript("""PRAGMA page_size=4096;
          CREATE TABLE archive(s BLOB PRIMARY KEY,data BLOB NOT NULL) WITHOUT ROWID;
          CREATE TABLE posting(q INTEGER,s BLOB,r BLOB,PRIMARY KEY(q,s)) WITHOUT ROWID;
          CREATE TABLE limits(stop BLOB NOT NULL);""")
        self.empty=self.pages()
        self.active=False
        self.selects=0
        def trace(sql):
            if self.active and sql.lstrip().upper().startswith("SELECT"):
                self.selects+=1
        self.db.set_trace_callback(trace)

    def pages(self):
        return 4096*self.db.execute("PRAGMA page_count").fetchone()[0]

    def write(self,i,words,arm,admission,replies):
        key=i.to_bytes(8,"big")
        buf=packed(words)
        self.db.execute("INSERT INTO archive VALUES(?,?)",(key,buf))
        if arm=="LatestRaw":
            stop=i if len(buf)<=26*(i+1) else i+1
            if i==0:
                self.db.execute("INSERT INTO limits VALUES(?)",(stop.to_bytes(8,"big"),))
            else:
                self.db.execute("UPDATE limits SET stop=?",(stop.to_bytes(8,"big"),))
        if arm in ("RawWrite","InternWrite"):
            require(admission in (b"\x00",b"\x01"),"one actual admission octet")
            if admission==b"\x01":
                return
        if arm in ("Fixed4","UniformParts") and len(words)<=4:
            return
        outputs=replies if arm=="UniformParts" else [None]*len(words)
        self.db.executemany("INSERT INTO posting VALUES(?,?,?)",
                            [(q,key,response) for q,response in zip(words,outputs,strict=True)])

    def lookup(self,q,latest):
        self.active=True
        try:
            return self.db.execute(LATEST if latest else ALL,(q,)).fetchall()
        finally:
            self.active=False

    def tally(self,c):
        require(c["sql"]==self.selects,"actual statement count")
        c["archive_bytes"]=self.db.execute("SELECT coalesce(sum(length(data)),0) FROM archive").fetchone()[0]
        c["index_postings"],c["index_reply_bytes"]=self.db.execute("SELECT count(*),coalesce(sum(length(r)),0) FROM posting").fetchone()
        c["index_key_model_bytes"]=15*c["index_postings"]
        c["page_bytes"]=self.pages()
        c["empty_page_bytes"]=self.empty
        self.db.close()


def run(rows,scheduled,expected_digest):
    db={a:Server() for a in ARMS}
    images={a:b"" for a in ARMS}
    counters={a:Counter(sql=0,modeled_bytes=0,blob_bytes=0,requests=0) for a in ARMS}
    uniform=Client("UniformParts")
    widths=[]
    truth=[]
    trace=sha256()
    for i,((words,calls),(sizes,forecasts)) in enumerate(zip(rows,scheduled,strict=True)):
        truth.append(words)
        for j,a in enumerate(ARMS):
            c=counters[a]
            old=images[a]
            admission=None
            replies=[]
            if a=="UniformParts":
                replies=uniform.write(words,True)
                images[a]=b"".join(uniform.codes)
            else:
                images[a],note=write(a,widths,old,words)
                if a in ("RawWrite","InternWrite"):
                    admission=bytes([int(note=="accepted")])
                    c["admission_write_bytes"]+=len(admission)
            b=images[a]
            require(len(b)==sizes[j] and len(b)<=26*(i+1),"sealed client allocation")
            trace.update(len(b).to_bytes(4,"big"))
            trace.update(b)
            if b!=old:
                c["full_image_rewrite_bytes"]+=len(b)
            c["peak_client_bytes"]=max(c["peak_client_bytes"],len(b))
            c["final_client_bytes"]=len(b)
            c["sources"]+=1
            c["cutoff_write_bytes"]+=8*(a=="LatestRaw")
            db[a].write(i,words,a,admission,replies)
        widths.append(len(words))
        for (step,q),(fs,mask) in zip(calls,forecasts,strict=True):
            oracle=tuple((j,ws) for j,ws in enumerate(truth) if q in ws)
            require(step==fs,"scheduled query")
            for j,a in enumerate(ARMS):
                c=counters[a]
                if a=="UniformParts":
                    route=uniform.route(q)[0]
                    local=uniform.local(q,Counter())
                else:
                    resident=decode_all(a,widths,images[a])
                    route=any(x is None for x in resident)
                    local={n:x for n,x in enumerate(resident) if x is not None and q in x}
                require(bool(mask&(1<<j))==route,"sealed global route")
                remote=db[a].lookup(q,a=="LatestRaw") if route else []
                require(len(remote)==len({key for key,blob in remote}) and remote==sorted(remote),"remote order/keys")
                found=dict(local)
                for key,buf in remote:
                    require(type(key) is bytes and len(key)==8 and type(buf) is bytes,"actual wire values")
                    source=int.from_bytes(key,"big")
                    require(0<=source<=i and source not in local,"no duplicate local row")
                    val=uniform.decode(source,q,buf) if a=="UniformParts" else takewords(buf,0,widths[source])[0]
                    found[source]=val
                require(tuple(sorted(found.items()))==oracle,"all source IDs and all ordered members")
                body=sum(len(buf) for _,buf in remote)
                keys=sum(len(key) for key,_ in remote)
                c.update(requests=1,sql=route,sql_without_rows=route and not remote,return_rows=len(remote),
                         blob_bytes=body,returned_key_bytes=keys,response_only_with_keys=keys+body,
                         modeled_bytes=16*route+keys+body,local_matches=len(local),total_answer_rows=len(oracle),
                         caller_bytes=sum(8+(52*len(ws)+7)//8 for _,ws in oracle),
                         old_only=bool(oracle) and oracle[-1][0]<i,multiple=len(oracle)>1)
    require(trace.hexdigest()==expected_digest,"whole client trajectory")
    for a in ARMS:
        db[a].tally(counters[a])
    return counters


def pair(tasks,a,b,k):
    ds=[]
    groups=defaultdict(list)
    for task,v in sorted(tasks.items()):
        x,y=v["plans"][a],v["plans"][b]
        if x["requests"]:
            diff=(x[k]-y[k])/x["requests"]
            groups[v["project"]].append(diff)
            ds.append(diff)
    mat=np.array([(sum(xs),len(xs)) for _,xs in sorted(groups.items())])
    perm=np.random.default_rng(840627).integers(len(mat),size=(10000,len(mat)))
    z=mat[perm].sum(axis=1)
    return dict(mean=float(np.mean(ds)),ci=np.quantile(z[:,0]/z[:,1],[.025,.975]).tolist(),lower=sum(d<0 for d in ds),
                higher=sum(d>0 for d in ds),tied=ds.count(0.0),tasks=len(ds),projects=len(mat))


def grade(verify):
    seal=get("seal.json")
    require(seal["upstream"]==upstream() and all(sh.digest(HERE/f)==h for f,h in seal["files"].items()),"published seal")
    forecasts=get("forecasts.json.gz")
    previous=sh.snapshot.read(OLD/"ledger.json.gz")
    ledger={p:{} for p in sh.PANELS}
    done=set()
    for panel,sid,task,project,rows in sources():
        key=panel+"/"+sid
        ft,fp,sched,signature=forecasts[key]
        require(key not in done and ft==task and fp==project,"session identity")
        done.add(key)
        measure=run(rows,sched,signature)
        inherited=previous[key]["methods"]
        for a in ("Fused","UniformParts"):
            for k in ("requests","sql","blob_bytes","return_rows","caller_bytes","modeled_bytes"):
                require(measure[a][k]==inherited[a].get(k,0),"cross-study baseline "+k)
        ledger[panel][task]=dict(project=project,plans=measure)
    require(done==set(forecasts),"all sessions")
    res={}
    for panel,tasks in ledger.items():
        byarm={}
        for a in ARMS:
            records=[r["plans"][a] for r in tasks.values()]
            tot=Counter()
            for row in records:
                tot.update(row)
            active=[r for r in records if r["requests"]]
            tot["peak_client_bytes"]=max((r["peak_client_bytes"] for r in records),default=0)
            byarm[a]=dict(total=dict(tot),macro={k:float(np.mean([r[k]/r["requests"] for r in active]))
                                              for k in ("sql","blob_bytes","response_only_with_keys","modeled_bytes")})
        paired={b:{k:pair(tasks,"InternWrite",b,k) for k in ("sql","blob_bytes","response_only_with_keys","modeled_bytes")}
                for b in ARMS if b!="InternWrite"}
        res[panel]=dict(plans=byarm,intern_minus=paired,sessions=len(tasks))
        print(panel,paired["UniformParts"]["modeled_bytes"])
    put("results.json",res,verify)
    put("task-counts.json.gz",ledger,verify)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    grade(cli.parse_args().verify)

