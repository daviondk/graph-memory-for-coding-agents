"""Timed playback of four exact readers against the same append-only SQLite server."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import platform
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns, sleep
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
sys.path.insert(0,str(ROUND/"point_refill"))
from run_points import BlockStore, Partial, frontier_rpc, load, prepare, write
import point
from certificates import Client

HASH = "b4816efc0dd9ee3615bba01c2a5bd131811f84c1f15a94fa03c0ebf7c93cb209"
MODES = ("full_map", "frontier12", "threats12", "threats16")
SOURCE = ROUND/"confirmation/events.json.gz"


def capture(path, ops, mode, delay, ref):
    widths = dict(full_map=2**63, frontier12=12, threats12=12, threats16=16)
    width = widths[mode]
    client = Client(1024, mode) if mode=="full_map" else Partial(1024,mode[:-2],width)
    observed = []
    writes = []
    waits = []
    real_answer = point.answer

    def serve(db, req):
        reply, cost = real_answer(db,req)
        start = perf_counter_ns()
        if delay:
            sleep(delay/1000)
        waits.append(perf_counter_ns()-start if delay else 0)
        return reply,cost

    with closing(BlockStore(path,"filelist")) as db, patch.object(frontier_rpc,"K",width):
        with patch.object(point,"answer",serve), point.endpoint(path) as (exchange,ledger,_):
            def map_fetch(f,tie,prior):
                req=point.frame(bytes([point.FRONTIER])+point.vint(f+1))
                res=exchange(req)
                scores,encoding=point.decode(res)
                return point.best(scores,f,tie,prior),req,res,encoding

            fetch = map_fetch if mode=="full_map" else exchange
            for op in ops:
                if op[0]=="w":
                    assert db.append(*op[1:])
                    start=perf_counter_ns()
                    client.update(op[3])
                    writes.append(perf_counter_ns()-start)
                    continue
                _,f,tie,prior,gold=op
                start=perf_counter_ns()
                ranked,_,req,reply=client.query(f,tie,prior,fetch)
                elapsed=perf_counter_ns()-start
                observed.append((ranked,gold,req,reply,elapsed))
    rank_sha=sha256()
    rows=[]
    for item,control in zip(observed,ref["rows"],strict=True):
        ranked,gold,req,reply,elapsed=item
        assert ranked==gold and req.hex()==control[3] and reply.hex()==control[4]
        rows.append((elapsed,len(req),len(reply)))
        rank_sha.update((json.dumps(ranked,separators=(",",":"))+"\n").encode())
    tx,rx,wire=ledger.seal()
    assert rank_sha.hexdigest()==ref["rank_sha"] and tx==ref["tx_sha"] and rx==ref["rx_sha"]
    assert len(waits)==sum(bool(row[1]) for row in rows) and client.cache.peak<=1024
    return dict(rows=rows,writes=writes,server_waits_ns=waits,rank_sha=ref["rank_sha"],
                tx_sha=tx,rx_sha=rx,bytes=wire["req"]+wire["reply"])


def archived_controls():
    sources=(ROUND/"strong_controls/frames.json.gz",ROUND/"point_refill/confirm-frames.json.gz")
    frames={key:value for path in sources for key,value in load(path)["cases"].items()}
    refs=dict(full_map="0/full_map",frontier12="12/frontier",threats12="12/threats",threats16="16/threats")
    return {(mode,repo):frames[f"confirmation/1024/{spec}/{repo}"]
            for mode,spec in refs.items() for repo in load(SOURCE)}


def validate_archive(raw,controls):
    keys=set(raw["runs"])
    assert len(keys)==144 and len(raw["order"])==144 and keys==set(raw["order"])
    for key,case in raw["runs"].items():
        block,delay,mode,repo=key.split("/",3)
        assert block in ("0","1","2") and delay in ("0","4")
        expected=controls[mode,repo]
        assert all(case[n]==expected[n] for n in ("rank_sha","tx_sha","rx_sha"))
        for (elapsed,outbound,inbound),row in zip(case["rows"],expected["rows"],strict=True):
            assert elapsed>=0 and outbound==len(row[3])//2 and inbound==len(row[4])//2
        waits=case["server_waits_ns"]
        assert len(waits)==sum(bool(row[3]) for row in expected["rows"])
        assert all((n>0 if delay=="4" else n==0) for n in waits)
        assert all(n>=0 for n in case["writes"])
        assert case["bytes"]==sum(outbound+inbound for _,outbound,inbound in case["rows"])


def run():
    controls=archived_controls()
    raw=dict(protocol=HASH,input_sha=sha256(SOURCE.read_bytes()).hexdigest(),
             python=platform.python_version(),sqlite=sqlite3.sqlite_version,os=platform.platform(),order=[],runs={})
    with TemporaryDirectory(dir=HERE) as tmp:
        jobs=[]
        for i,(repo,events) in enumerate(load(SOURCE).items()):
            ops,_=prepare(events,"B")
            mid=sum(op[0]=="w" for op in ops)//2
            base=Path(tmp)/f"{i}.sqlite"
            pos=0
            with closing(BlockStore(base,"filelist",True)) as db:
                while db.next_id<mid:
                    op=ops[pos]
                    pos+=1
                    if op[0]=="w":
                        assert db.append(*op[1:])
                assert db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()==(0,0,0)
            jobs.append((repo,base,ops[pos:]))
        for block in range(3):
            for i,(repo,base,ops) in enumerate(jobs[block:]+jobs[:block]):
                for delay in ((0,4) if (block+i)%2==0 else (4,0)):
                    shift=(block+i+delay//4)%4
                    order=MODES[shift:]+MODES[:shift]
                    for mode in (order if (block+i)%2==0 else reversed(order)):
                        trial=Path(tmp)/"trial.sqlite"
                        shutil.copyfile(base,trial)
                        key=f"{block}/{delay}/{mode}/{repo}"
                        raw["order"].append(key)
                        ref=controls[mode,repo]
                        raw["runs"][key]=capture(trial,ops,mode,delay,ref)
                        trial.unlink()
            print("Timing block completed",block+1,flush=True)
    return raw


def summary(raw):
    result={}
    for block in range(3):
        for delay in (0,4):
            for mode in MODES:
                prefix=f"{block}/{delay}/{mode}/"
                cases=[v for k,v in raw["runs"].items() if k.startswith(prefix)]
                assert len(cases)==6
                rows=[row for v in cases for row in v["rows"]]
                elapsed=sorted(r[0] for r in rows)
                assert len(rows)==733
                result[prefix[:-1]]=dict(queries=len(rows),read_ns=sum(elapsed),
                    online_ns=sum(elapsed)+sum(sum(v["writes"]) for v in cases),
                    p95_ns=elapsed[ceil(len(rows)*0.95)-1],
                    server_wait_ns=sum(sum(v["server_waits_ns"]) for v in cases),
                    calls=sum(len(v["server_waits_ns"]) for v in cases),
                    application_bytes=sum(v["bytes"] for v in cases))
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    assert sha256((HERE/"LATENCY_PROTOCOL.md").read_bytes()).hexdigest()==HASH
    arc=HERE/"latency-runs.json.gz"
    out=HERE/"latency-results.json"
    if not args.verify:
        write(arc,run())
    data=load(arc)
    assert data["protocol"]==HASH and data["input_sha"]==sha256(SOURCE.read_bytes()).hexdigest()
    validate_archive(data,archived_controls())
    results=summary(data)
    if args.verify:
        assert results==load(out)
    else:
        write(out,results)
    print("Verified 144 timed replays on the second external cohort.")
