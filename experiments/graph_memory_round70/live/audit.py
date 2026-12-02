"""Reproduce the serialized append, full historical sets and old/new SQLite snapshots separately."""
import argparse
from hashlib import sha256
from math import lcm
from pathlib import Path
from tempfile import TemporaryDirectory

from measure import db_at,start_database
from online import HERE,MODES,R69,OnlineEncoder,batches,codec,panels


def ranked(window,mask):
    weight=lcm(*(d for d,_ in window))
    scores={}
    keys={}
    for j,(d,files) in enumerate(window):
        if mask&(1<<j):
            for idx,file in enumerate(files):
                scores[file]=scores.get(file,0)+weight//d
                keys[file]=(-j,idx)
    return sorted(scores,key=lambda f:(-scores[f],*keys[f]))[:3]


def truth(window,exhaustive):
    if exhaustive:
        masks=range(1<<len(window))
    else:
        masks=set()
        support={}
        for i,(_,files) in enumerate(window):
            for f in files:
                support[f]=support.get(f,0)|(1<<i)
                masks.add(support[f])
    return tuple(sorted({f for m in masks for f in ranked(window,m)})),len(masks)


def unpack_uint(b,i):
    v=shift=0
    while True:
        byte=b[i]
        i+=1
        v+=(byte&127)<<shift
        if byte<128:
            return v,i
        shift+=7


def extracted(b,mode):
    if mode=="raw" or mode=="tagged" and b[:2]!=bytes((128,0)):
        return b
    length,start=unpack_uint(b,2 if mode=="tagged" else 0)
    return b[start+length:]


def inspect(panel,streams,samples,tmp):
    raw=codec.read(HERE/"results.json")
    events=batches(streams,1,-1 if panel=="topics" else 0)[0]
    all_truth={}
    mask_counts={"all":0,"support":0}
    for s,seq in enumerate(streams):
        for t in range(len(seq)):
            for left in range(max(0,t-15),t+1):
                win=seq[left:t+1]
                exhaustive=panel!="topics" or len(win)<=6
                winners,n=truth(win,exhaustive)
                all_truth[s,left,t]=winners
                mask_counts["all" if exhaustive else "support"]+=n
    checks={}
    for mode in MODES:
        enc=OnlineEncoder(mode)
        input_name="exceptions" if mode=="tagged" else mode
        expected={(s,t):codec.pack(b) if mode=="tagged" else b
                  for s,t,b in codec.prepare(streams,input_name)[1]}
        fp=tmp/(panel+"-"+mode+".db")
        # A separate fixed replay pins the old snapshot before every transaction, then
        # checks the actual new row before/after commit and after refreshing the reader.
        w=start_database(fp)
        r=db_at(fp)
        digest=sha256()
        q_checks=snapshot_rows=0
        try:
            for i,(sid,t,den,paths) in enumerate(events):
                r.execute("BEGIN")
                assert r.execute("SELECT COUNT(*) FROM state").fetchone()[0]==i
                b=enc.append(sid,t,den,paths)
                assert b==expected[sid,t]
                sql="SELECT b FROM body WHERE s=? AND t=?"
                ids=(sid,t)
                w.execute("BEGIN IMMEDIATE")
                w.execute("INSERT INTO state VALUES(?,?)",ids)
                w.execute("INSERT INTO body VALUES(?,?,?)",(*ids,b))
                assert r.execute(sql,ids).fetchone() is None
                w.execute("COMMIT")
                assert r.execute(sql,ids).fetchone() is None
                r.execute("COMMIT")
                from_db=r.execute(sql,ids).fetchone()[0]
                assert from_db==expected[ids]
                raw_source=extracted(from_db,mode)
                pos=0
                source_fields=[]
                while pos<len(raw_source):
                    val,pos=unpack_uint(raw_source,pos)
                    source_fields.append(val)
                assert source_fields==[den,*paths]
                assert raw_source==codec.encode_list(source_fields)
                digest.update(codec.encode_list((sid,t,len(from_db)))+from_db)
                snapshot_rows+=3
                for left in range(max(0,t-15),t+1):
                    key=(sid,left,t)
                    assert codec.lookup(r,mode,(*key,None))==all_truth[key]
                    q_checks+=1
            assert r.execute("PRAGMA integrity_check").fetchone()==("ok",)
        finally:
            r.close()
            w.close()
        concurrent=0
        for ratio in (1,8):
            key=panel+"/"+str(ratio)
            for record in samples[key]:
                if record["mode"]!=mode:
                    continue
                v=record["volume"]
                tm=record["timings"]
                assert v["rows_hash"]==digest.hexdigest()
                assert len(v["transaction_frames"])==len(events)
                assert sum(v["transaction_frames"])==v["frames"]
                assert 32+v["frames"]*(4096+24)==v["wal_bytes"]
                assert v["last_db_pages"]*4096==v["main_bytes"]
                assert v["peak_workspace_bytes"]<10*1024**2
                assert len(tm["reads"])==len(tm["commits"])==len(tm["snapshot_counts"])==len(events)
                assert all(len(q)==ratio for q in tm["reads"])
                assert all(x==[i+1,i+1,min(i+2,len(events))] for i,x in enumerate(tm["snapshot_counts"]))
                assert v["rows_hash"]==raw[key]["plans"][mode]["volume"]["rows_hash"]
                concurrent+=len(events)-1
        checks[mode]=dict(online_rows_identical_to_offline=len(events),row_sha256=digest.hexdigest(),
                          direct_new_row_visibility_probes=snapshot_rows,range_answers=q_checks,
                          measured_overlapping_transactions=concurrent)
    return dict(range_windows=len(all_truth),mask_counts=mask_counts,plans=checks)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    samples=codec.read(HERE/"samples.json.gz")
    results={}
    meta={}
    for label,streams in panels():
        with TemporaryDirectory(dir=HERE,prefix=".audit-") as tmp:
            results[label]=inspect(label,streams,samples,Path(tmp))
        if label=="topics":
            path=R69/"archive/bench.py"
            total=1
        else:
            path=R69/("reachability/swe.json.gz" if label=="swe" else "transfer/swe-agent.json.gz")
            total=len(codec.read(path))
        meta[label]=dict(source_file=str(path.relative_to(R69)).replace("\\","/"),
                         sha256=sha256(path.read_bytes()).hexdigest(),episodes=total,
                         empty=total-len(streams),events=sum(map(len,streams)),max_events=max(map(len,streams)))
    codec.save(HERE/"audit.json",results,args.verify)
    codec.save(HERE/"inputs.json",meta,args.verify)
    print({k:(v["range_windows"],v["mask_counts"]) for k,v in results.items()})
