"""Benchmark one physical index per codec and validate answers outside the measurement interval."""
import gc
import platform
import shutil
import sqlite3
import tempfile
from pathlib import Path
from statistics import median
import sys
import time
import psutil
from physical import CODEC, HERE, PLANS, QUERY, answer, build, connect, frames, h, lookup, truth
from roster import make, read, write


def shuffle(v,tag):return sorted(v,key=lambda x:h(tag+"/"+str(x)))


def run():
    assert not (HERE/"measurements.json.gz").exists(),"Frozen timing already exists"
    roster=read("roster.json");assert make()==roster
    panel=roster["panel"];cases,known=frames()
    proc=psutil.Process();aff=proc.cpu_affinity();core=aff[-1];proc.cpu_affinity([core])
    timer=time.perf_counter_ns
    env=dict(platform=platform.platform(),cpu=platform.processor(),available_cores=aff,physical_cores=psutil.cpu_count(logical=False),
             active_core=core,sqlite=sqlite3.sqlite_version,python=sys.version,clock=str(time.get_clock_info("perf_counter")),
             system_load_before=psutil.cpu_percent(interval=.3))
    gz=[];construction={p:[] for p in PLANS};info={};answers={};hashes={};rowshot={};db={}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".sql-") as work:
        paths={}
        for rep in range(3):
            for p in shuffle(PLANS,"build"+str(rep)):
                path=Path(work)/(p+str(rep)+".sqlite")
                t=timer();build(path,p,cases);delta=timer()-t
                construction[p].append(delta);paths[p]=path
        for p,path in paths.items():
            db[p]=connect(path)
            check=db[p].execute("PRAGMA integrity_check").fetchone()[0];assert check=="ok"
            count,n=db[p].execute("SELECT COUNT(*),SUM(length(record)) FROM memory").fetchone()
            page=db[p].execute("PRAGMA page_size").fetchone()[0];assert count==roster["records"] and page==4096
            info[p]=dict(bytes=path.stat().st_size,payload=n,sessions=count,sha=h(path.read_bytes()))
            for key,blob in db[p].execute("SELECT session,record FROM memory"):
                if p in known[key]:assert known[key][p]==blob
            if p in ("varint_raw","ordered_exact"):
                shutil.copyfile(path,HERE/(p+".sqlite"))
        for r in panel:
            k=r["key"];answers[k]=truth(cases[k],r["mask"])
            for p in PLANS:
                rowshot[k,p]=lookup(db[p],p,k)
                assert all(answer(rowshot[k,p],r["mask"],kind)==answers[k][kind] for kind in ("top","second"))
            hashes[k]={m:h(repr(x)) for m,x in answers[k].items()}
        # Seven crossed blocks of per-session measurements; the first pass only warms.
        for rep in range(-1,7):
            for r in shuffle(panel,"r72/sql/order/"+str(rep)):
                k=r["key"];mask=r["mask"]
                for task in shuffle(["fetch","top_db","top_hot","second_db","second_hot"],str(rep)+"/"+k):
                    for p in shuffle(PLANS,str(rep)+"/"+k+"/"+task):
                        t=timer()
                        if task=="fetch":
                            output=lookup(db[p],p,k)
                        else:
                            contract,access=task.split("_")
                            rows=lookup(db[p],p,k) if access=="db" else rowshot[k,p]
                            output=answer(rows,mask,contract)
                        delta=timer()-t
                        assert output==(rowshot[k,p] if task=="fetch" else answers[k][contract])
                        if rep>=0:gz.append([rep,k,task,p,delta])
            print("Timing block",rep,flush=True)
        for con in db.values():assert con.in_transaction;con.close()
    env["system_load_after"]=psutil.cpu_percent(interval=.3);proc.cpu_affinity(aff)
    write("measurements.json.gz",dict(build_ns=construction,panels=hashes,files=info,env=env,ns=gz))


if __name__=="__main__":run()
