"""Join the original causal inputs, literal answer, sealed routing and exact old BLOBs off-clock."""
from collections import Counter
import gzip
import hashlib
import json

from engine import Archive, NAMES, R84, Traced, general
from server import Server


def compact(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()


def digest(value):
    return hashlib.sha256(compact(value)).hexdigest()


def read(path):
    data=path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def store(path,value):
    raw=compact(value)+b"\n"
    with path.open("xb") as f:
        f.write(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


def load_tasks():
    directory = R84/"general"
    assert general.seal()==read(directory/"seal.json")
    frozen = read(directory/"forecasts.json.gz")
    ledger = read(directory/"ledger.json.gz")
    tasks = {}
    catalog = {}
    for panel,sid,task,project,rows in general.inputs():
        key=panel+"/"+sid
        t,p,h,forecasts=frozen[key]
        assert [t,p,h]==[task,project,digest(rows)] and len(forecasts)==len(rows)
        expected=[]
        hist=[]
        for words,calls in rows:
            hist.append(words)
            for _,q in calls:
                expected.append([(i,w) for i,w in enumerate(hist) if q in w])
        tasks[key]=(rows,expected)
        counts=check_trace(key,rows,expected,forecasts,ledger[key])
        catalog[key]=dict(panel=panel,task=task,project=project,sources=len(rows),reads=len(expected),
                          sha_input=h,sha_answers=digest(expected),counts=counts)
    assert tasks.keys()==frozen.keys()
    return tasks,catalog


def check_trace(key,rows,expected,forecasts,old):
    counts={}
    for name in NAMES:
        clone=Traced(name)
        client=general.Client(name)
        archived=Server(name)
        record=Counter()
        ix=0
        try:
            for i,(words,calls) in enumerate(rows):
                clone.append(words)
                replies=client.write(words,True)
                archived.write(i,words,replies)
                assert clone.codes==client.codes if name!="Fused" else not clone.codes
                for j,(step,q) in enumerate(calls):
                    before=len(clone.calls)
                    got=clone.read(q)
                    assert got==expected[ix],(key,i,j,name)
                    ix+=1
                    frozen_step,mask=forecasts[i][1][j]
                    should=bool(mask & (1 << general.MODES.index(name)))
                    assert step==frozen_step and len(clone.calls)==before+should
                    if should:
                        sqlrows=archived.query(q)
                        assert sqlrows==clone.calls[-1]
                        record.update(sql=1,rows=len(sqlrows),source_keys=sum(len(k) for k,b in sqlrows),
                                      blob_bytes=sum(len(b) for k,b in sqlrows))
            assert ix==len(expected) and clone.selects==record["sql"]
            original=old["modes"][name]["metrics"]
            assert all(record[k]==original.get(k,0) for k in ("sql","rows","source_keys","blob_bytes"))
        finally:
            clone.close()
            archived.db.close()
        counts[name]={k:record[k] for k in ("sql","rows","source_keys","blob_bytes")}
    return counts


if __name__=="__main__":
    tasks,_=load_tasks()
    print("Verified",len(tasks),"sessions against literal full-history outputs, frozen routes and SQLite BLOB bytes.")

