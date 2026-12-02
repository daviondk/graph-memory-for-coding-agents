"""Serialize, reload, advance and score every R86 trace prefix; measure cold logical reads."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter_ns
import zlib
os.environ["OPENBLAS_NUM_THREADS"]="1"
import numpy as np

from formats import State, Journal, images, restore
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import study


HERE=Path(__file__).resolve().parent
MODES=("J0","J0z","J1","J1z","S0","S0z","S1","S1z")


def rank(s,w):
    ids,x=s.matrix()
    order=np.argsort(-(x@w),kind="stable")[:5]
    return [ids[i] for i in order]


def same(a,b):
    return a.searches==b.searches and a.files==b.files and a.reads==b.reads


def advance(s,j,receipts,row,first):
    for start,f in receipts:
        if start>first:
            s.confirm(start,f)
            if j is not None:
                j.confirm(start,f)
    s.write(row)
    if j is not None:
        j.write(row)


def sanity(w):
    # The second receipt is late. Its smaller start must not become the most recent start.
    s,j=State(),Journal()
    first=7
    advance(s,j,[],(10,20,30),first)
    advance(s,j,[(9,90),(8,90),(3,50)],(10,20,30),first)
    for blob in images(first,s,j)[0]:
        t,cold,log=restore(blob)
        assert t==first and same(s,cold) and cold.reads[90]==(2,9)
        assert same(s,restore(blob,keep_log=False)[1])
        advance(cold,log,[(11,30)],(60,70),first)
        assert cold.searches==3 and len(rank(cold,w))==5 and cold.files[60][0]==3
        if log is not None:
            assert len(log.batches)==3 and log.batches[-1][1]==(60,70)


def timing(pair,w,top,coin):
    samples=[[],[]]
    for repeat in range(3):
        i=(coin+repeat)%2
        for arm in (i,1-i):
            begin=perf_counter_ns()
            t,state,_=restore(pair[arm],keep_log=False)
            ordered=rank(state,w)
            samples[arm].append(perf_counter_ns()-begin)
            assert ordered==top
    return samples


def session(sid,events,w,panel,measure_times,old_times):
    searches,opens=events
    s,j=State(),Journal()
    prev=[]
    full_rank={}
    records=[]
    times=[]
    digest=sha256()
    if not searches:
        return records,times,digest.hexdigest()
    first=searches[0][0]
    accepted=sorted((end,start,f) for start,end,f in opens)
    next_receipt=0
    switches=int(sid[:8],16)%2
    edges=nreads=0
    for i,(t,row) in enumerate(searches):
        arrived=[]
        while next_receipt<len(accepted) and accepted[next_receipt][0]<t:
            end,start,f=accepted[next_receipt]
            arrived.append((start,f))
            next_receipt+=1
        edges+=len(row)
        nreads+=sum(start>first for start,f in arrived)
        advance(s,j,arrived,row,first)
        for old_first,cold,log in prev:
            advance(cold,log,arrived,row,old_first)
            assert same(s,cold)
            if log is not None:
                assert j.batches==log.batches
        all_blobs,dct=images(first,s,j)
        size=[len(b) for b in all_blobs]
        winners=(min(range(4),key=size.__getitem__),min(range(4,8),key=size.__getitem__))
        # Source-only rank construction, independent of decoded or incrementally summarized data.
        past=[f for start,end,f in opens if first<start and end<t]
        hist=[v for end,v in searches if end<=t]
        pool,x,_,_=study.encode(hist,past)
        top=[pool[k] for k in np.argsort(-(x[:,:len(w)]@w),kind="stable")[:5]]
        assert top==rank(s,w)
        prev=[]
        for idx,b in enumerate(all_blobs):
            digest.update(len(b).to_bytes(4,"big")+b)
            first_read,cold,log=restore(b)
            assert first_read==first and same(s,cold) and rank(cold,w)==top
            if idx<4:
                assert log.batches==j.batches
            if idx in winners:
                prev.append((first_read,cold,log))
        pair=[all_blobs[k] for k in winners]
        for b in pair:
            assert same(s,restore(b,keep_log=False)[1])
        records.append([t,dct,i+1,edges,nreads,len(s.files),len(s.reads),*size])
        if panel in study.TEST:
            coin=(switches+i)%2
            row_times=timing(pair,w,top,coin) if measure_times else old_times[i]
            assert len(row_times)==2 and all(len(times_)==3 and min(times_)>0 for times_ in row_times)
            times.append(row_times)
    return records,times,digest.hexdigest()


def summarize(sids,logs,clock,meta):
    cols=("bytes","raw","uncompacted","state_smaller","tie","log_smaller","dictionary",
          "journal_edges","journal_read_events","state_search_rows","state_read_rows","time")
    session_rows=[]
    totals=Counter()
    for sid in sids:
        m=Counter()
        for i,row in enumerate(logs[sid]):
            stamp,dct,count,edges,nreads,keys,rkeys,*sz=row
            ja=min(range(4),key=sz.__getitem__)
            sa=min(range(4,8),key=sz.__getitem__)
            j,s=sz[ja],sz[sa]
            m.update(bytes=s-j,raw=min(sz[4],sz[6])-min(sz[0],sz[2]),
                     uncompacted=min(sz[4:6])-min(sz[:2]),state_smaller=int(s<j),
                     tie=int(s==j),log_smaller=int(s>j),dictionary=dct,journal_edges=edges,
                     journal_read_events=nreads,state_search_rows=keys,state_read_rows=rkeys,
                     journal_bytes=j,state_bytes=s,raw_journal=min(sz[0],sz[2]),raw_state=min(sz[4],sz[6]),
                     simple_journal=min(sz[:2]),simple_state=min(sz[4:6]))
            m["winner_"+MODES[ja]]+=1
            m["winner_"+MODES[sa]]+=1
            if sid in clock:
                tj,ts=[median(a) for a in clock[sid][i]]
                m.update(time=ts-tj,journal_ns=tj,state_ns=ts)
        n=len(logs[sid])
        totals.update(m)
        if n:
            session_rows.append((meta[sid]["project"],{k:m[k]/n for k in cols}))
    if not session_rows:
        raise ValueError("empty panel")
    groups=sorted({p for p,v in session_rows})
    ids=[groups.index(p) for p,v in session_rows]
    draws=np.random.default_rng(870418).integers(len(groups),size=(10000,len(groups)))
    den=np.bincount(ids)[draws].sum(1)
    summary={}
    for col in ("bytes","time","raw","uncompacted"):
        if col=="time" and not any(sid in clock for sid in sids):
            continue
        x=np.array([v[col] for p,v in session_rows])
        means=np.bincount(ids,weights=x)[draws].sum(1)/den
        summary[col]=dict(mean=float(x.mean()),ci95=np.quantile(means,[.025,.975]).tolist())
    return dict(sessions=len(sids),active=len(session_rows),active_projects=len(groups),
                snapshots=sum(len(logs[sid]) for sid in sids),totals=totals,deltas=summary)


def save(path,obj,verify):
    path=HERE/path
    if verify:
        assert study.json_input(path)==obj,path.name
    else:
        body=(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
        with path.open("xb") as f:
            f.write(gzip.compress(body,mtime=0) if path.suffix==".gz" else body)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    raw,meta,refs=study.inputs()
    study.check_splits(meta)
    fits=study.json_input(HERE.parent/"results.json")
    weights=np.array([fits["train"]["fits"]["Flat"]["weights"][f] for f in study.FLAT])
    sanity(weights)
    clock=study.json_input(HERE/"times.json.gz") if args.verify else {}
    receipts={}
    logs={}
    for sid,v in sorted(meta.items()):
        panel=v["panel"]
        log,measured,fp=session(sid,raw[sid],weights,panel,args.collect,clock.get(sid,[]))
        receipts[sid]=fp
        logs[sid]=log
        if panel in study.TEST:
            if args.verify:
                assert measured==clock[sid]
            else:
                clock[sid]=measured
    report={p:summarize([sid for sid,v in sorted(meta.items()) if v["panel"]==p],logs,clock,meta)
            for p in sorted(study.TRAIN|set(study.TEST))}
    save("inputs.json",refs,args.verify)
    save("snapshots.json.gz",logs,args.verify)
    save("fingerprints.json.gz",receipts,args.verify)
    save("times.json.gz",clock,args.verify)
    save("results.json",report,args.verify)
    if args.collect:
        save("machine.json",dict(python=platform.python_version(),platform=platform.platform(),
             processor=platform.processor(),numpy=np.__version__,zlib=zlib.ZLIB_RUNTIME_VERSION),False)
    for p,r in report.items():
        print(p,r["snapshots"],r["totals"]["journal_bytes"],r["totals"]["state_bytes"],r["deltas"])


if __name__=="__main__":
    main()
