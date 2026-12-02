"""Synchronous WAL commits and independent readers retaining a snapshot across the next commit."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes
import hashlib
import os
from pathlib import Path
import platform
import sqlite3
from statistics import median
import struct
from tempfile import TemporaryDirectory
import threading
from time import perf_counter_ns as tick

from online import HERE,MODES,R69,OnlineEncoder,batches,codec,panels


def io_bytes():
    if os.name!="nt":
        return None
    counts=(ctypes.c_ulonglong*6)()
    kernel=ctypes.windll.kernel32
    if not kernel.GetProcessIoCounters(ctypes.c_void_p(-1),ctypes.byref(counts)):
        raise ctypes.WinError()
    return counts[4]


def difference(a,b):
    return None if a is None else b-a


def db_at(path):
    db=sqlite3.connect(path,isolation_level=None,timeout=5)
    db.execute("PRAGMA cache_size=-4096")
    db.execute("PRAGMA wal_autocheckpoint=0")
    db.execute("PRAGMA synchronous=FULL")
    return db


def start_database(path):
    db=db_at(path)
    db.execute("PRAGMA page_size=4096")
    assert db.execute("PRAGMA journal_mode=WAL").fetchone()==("wal",)
    db.execute("CREATE TABLE state(s INTEGER,t INTEGER,PRIMARY KEY(s,t)) WITHOUT ROWID")
    db.execute("CREATE TABLE body(s INTEGER,t INTEGER,b BLOB,PRIMARY KEY(s,t)) WITHOUT ROWID")
    assert db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()==(0,0,0)
    return db


def read_packets(path,mode,packets,committed,pinned,ready,aborted):
    records=[]
    db=db_at(path)
    try:
        db.execute("PRAGMA query_only=ON")
        ready.set()
        for i,packet in enumerate(packets):
            assert committed[i].wait(15) and not aborted.is_set()
            db.execute("BEGIN")
            before=db.execute("SELECT COUNT(*) FROM state").fetchone()[0]
            assert before==i+1
            pinned[i].set()
            q_times=[]
            for args,gold in packet:
                a=tick()
                got=codec.lookup(db,mode,args)
                b=tick()
                assert got==gold,(i,mode,args)
                q_times.append([a,b])
            if i+1<len(packets):
                assert committed[i+1].wait(15) and not aborted.is_set()
            previous=db.execute("SELECT COUNT(*) FROM state").fetchone()[0]
            assert previous==before
            db.execute("COMMIT")
            latest=db.execute("SELECT COUNT(*) FROM state").fetchone()[0]
            assert latest==min(i+2,len(packets))
            records.append(([before,previous,latest],q_times))
        return records
    finally:
        db.close()


def inspect_wal(path):
    buf=path.read_bytes()
    magic,version,page=struct.unpack_from(">III",buf)
    assert magic in (0x377f0682,0x377f0683) and version==3007000 and page==4096
    assert (len(buf)-32)%(page+24)==0
    frames=[]
    for pos in range(32,len(buf),24+page):
        pg,commit=struct.unpack_from(">II",buf,pos)
        assert pg>0 and buf[pos+8:pos+16]==buf[16:24]
        frames.append((pg,commit))
    commits=[i+1 for i,(_,n) in enumerate(frames) if n]
    return dict(wal_bytes=len(buf),frames=len(frames),distinct_dirty_pages=len({p for p,_ in frames}),
                transaction_frames=[n-m for m,n in zip([0]+commits,commits)],last_db_pages=frames[-1][1])


def unpack_source(mode,buf):
    if mode=="tagged":
        return buf[codec.offsets(buf)[1]:]
    return codec.source(buf,mode)


def measure(mode,events,packets):
    with TemporaryDirectory(dir=HERE,prefix=".wal-") as tmp:
        path=Path(tmp)/"archive.db"
        wal=Path(str(path)+"-wal")
        shm=Path(str(path)+"-shm")
        db=start_database(path)
        before_db=path.stat().st_size
        committed=[threading.Event() for _ in events]
        pinned=[threading.Event() for _ in events]
        ready,aborted=threading.Event(),threading.Event()
        writer=OnlineEncoder(mode)
        writes=[]
        try:
            with ThreadPoolExecutor(1) as service:
                future=service.submit(read_packets,path,mode,packets,committed,pinned,ready,aborted)
                try:
                    assert ready.wait(15)
                    io_start=io_bytes()
                    start=tick()
                    for i,(sid,t,den,paths) in enumerate(events):
                        if i and not pinned[i-1].wait(15):
                            if future.done():
                                future.result()
                            raise TimeoutError("Reader did not pin the previous commit")
                        began=tick()
                        buf=writer.append(sid,t,den,paths)
                        made=tick()
                        db.execute("BEGIN IMMEDIATE")
                        db.execute("INSERT INTO state VALUES(?,?)",(sid,t))
                        db.execute("INSERT INTO body VALUES(?,?,?)",(sid,t,buf))
                        db.execute("COMMIT")
                        ended=tick()
                        committed[i].set()
                        writes.append([began,made,ended])
                    observations=future.result(timeout=15)
                    drained=tick()
                    io_committed=io_bytes()
                    checkpoint_start=tick()
                    cp=db.execute("PRAGMA wal_checkpoint(FULL)").fetchone()
                    finished=tick()
                    io_complete=io_bytes()
                finally:
                    aborted.set()
                    for flag in committed+pinned:
                        flag.set()
            # Timing ends before post-run validation and parsing the physical WAL.
            volume=inspect_wal(wal)
            assert cp==(0,volume["frames"],volume["frames"])
            assert len(volume["transaction_frames"])==len(events)
            assert volume["last_db_pages"]*4096==path.stat().st_size
            disk_before_checkpoint=before_db+volume["wal_bytes"]+shm.stat().st_size
            disk_after_checkpoint=path.stat().st_size+volume["wal_bytes"]+shm.stat().st_size
            assert max(disk_before_checkpoint,disk_after_checkpoint)<10*1024**2
            assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
            h=hashlib.sha256()
            payload=source=tagged=0
            stored=db.execute("SELECT s,t,b FROM body ORDER BY s,t")
            for (s,t,b),(sid,j,den,files) in zip(stored,events,strict=True):
                assert (s,t)==(sid,j)
                body=unpack_source(mode,b)
                assert body==codec.encode_list((den,*files))
                h.update(codec.encode_list((s,t,len(b)))+b)
                payload+=len(b)
                source+=len(body)
                tagged+=mode=="tagged" and b.startswith(codec.TAG)
            volume.update(main_bytes=path.stat().st_size,pre_main_bytes=before_db,shm_bytes=shm.stat().st_size,
                          peak_workspace_bytes=max(disk_before_checkpoint,disk_after_checkpoint),
                          os_writes_before_checkpoint=difference(io_start,io_committed),
                          os_writes_during_checkpoint=difference(io_committed,io_complete),
                          os_writes_total=difference(io_start,io_complete),
                          payload_bytes=payload,source_bytes=source,marked=tagged,rows_hash=h.hexdigest())
            timings=dict(elapsed_ns=finished-start,active_ns=drained-start,checkpoint_ns=finished-checkpoint_start,
                         commits=[[a-start,b-start,c-start] for a,b,c in writes],
                         reads=[[[a-start,b-start] for a,b in q] for _,q in observations],
                         snapshot_counts=[v for v,_ in observations])
            return volume,timings
        finally:
            db.close()


def percentile(v,p):
    return sorted(v)[(len(v)*p-1)//100]


def times_us(values):
    if not values:
        return None
    return dict(p50=round(median(values)/1000,3),p95=round(percentile(values,95)/1000,3))


def summary(records):
    rows={}
    for mode in MODES:
        runs=[entry for entry in records if entry["mode"]==mode]
        blocks=[r["timings"] for r in runs]
        volumes=[r["volume"] for r in runs]
        reference=volumes[0]
        constant={k:v for k,v in reference.items() if not k.startswith("os_") and k!="transaction_frames"}
        assert all(all(v[k]==c for k,c in constant.items()) for v in volumes)
        commits=[c for b in blocks for c in b["commits"]]
        reads=[q for b in blocks for q in b["reads"]]
        full=[end-start for p in reads for j,(start,end) in enumerate(p) if j%2==0]
        point=[end-start for p in reads for j,(start,end) in enumerate(p) if j%2==1]
        overlapping=[sum(any(s<wr[2] and e>wr[0] for s,e in read)
                         for read,wr in zip(b["reads"][:-1],b["commits"][1:])) for b in blocks]
        totals=[round(b["elapsed_ns"]/1e6,3) for b in blocks]
        rows[mode]=dict(volume=constant,elapsed_ms=totals,median_elapsed_ms=median(totals),
                        commit_us=times_us([c-a for a,_,c in commits]),prep_us=times_us([b-a for a,b,_ in commits]),
                        sql_commit_us=times_us([c-b for _,b,c in commits]),full_us=times_us(full),point_us=times_us(point),
                        checkpoint_ms=[round(b["checkpoint_ns"]/1e6,3) for b in blocks],
                        overlapping_read_batches=overlapping,
                        os_io={k:[v[k] for v in volumes] for k in reference if k.startswith("os_")},
                        wal_to_raw=round(reference["wal_bytes"]/reference["source_bytes"],2))
    return rows


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true",help="Recompute all aggregates from frozen measurements.")
    args=cli.parse_args()
    raw=codec.read(HERE/"samples.json.gz") if args.verify else {}
    summary_out={}
    for label,streams in panels():
        for ratio in (1,8):
            key=f"{label}/{ratio}"
            events,packets=batches(streams,ratio,-1 if label=="topics" else 0)
            if not args.verify:
                raw[key]=[]
                warm_events,warm_packets=batches([streams[0][:4]],ratio,-1 if label=="topics" else 0)
                for mode in MODES:
                    measure(mode,warm_events,warm_packets)
                for i in range(3):
                    for mode in MODES[i:]+MODES[:i]:
                        volume,timings=measure(mode,events,packets)
                        raw[key].append(dict(mode=mode,volume=volume,timings=timings))
            summary_out[key]=dict(events=len(events),full_per_run=len(events)*(1 if ratio==1 else 4),
                                  point_per_run=len(events)*(0 if ratio==1 else 4),plans=summary(raw[key]))
            print(key,[v["median_elapsed_ms"] for v in summary_out[key]["plans"].values()],flush=True)
    codec.save(HERE/"results.json",summary_out,args.verify)
    if not args.verify:
        codec.save(HERE/"samples.json.gz",raw,False)
        codec.save(HERE/"environment.json",dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version,
                  os=platform.platform(),page_bytes=4096,cache_kib=4096,synchronous="FULL",wal_autocheckpoint=0),False)
