"""Run a real SQLite client/server with a controlled serial service charge per byte."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import socket
import sqlite3
import statistics
import sys
import time

import numpy as np
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"timing"))
import measure as parent
import socket86
from socket86 import ACK, WIDTH, Remote, require, study, previous, receive, send
from wire import Archive

RATE=32768
SEED=860714
ARMS=parent.ARMS


def service(ns):
    start=time.perf_counter_ns()
    goal=start+ns
    if ns>350000:
        time.sleep((ns-220000)/1e9)
    while time.perf_counter_ns()<goal:
        pass
    return time.perf_counter_ns()-start


def serve(pipe):
    db=None
    with socket.socket() as listener:
        listener.bind(("127.0.0.1",0))
        listener.listen(1)
        listener.settimeout(45)
        pipe.send(listener.getsockname())
        sock,_=listener.accept()
        with sock:
            sock.settimeout(60)
            sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            while True:
                msg=receive(sock)
                op=msg[:1]
                if op==b"X":
                    require(db is None,"open session at shutdown")
                    send(sock,ACK)
                    break
                if op==b"B":
                    require(db is None and len(msg)==2 and msg[1] in (0,4),"session control")
                    db,index,delay=Archive(),0,msg[1]
                    planned=actual=total_bytes=0
                    seen=[]
                    answer=ACK
                elif op==b"W":
                    width=WIDTH.unpack_from(msg,1)[0]
                    db.write(index,previous.unraw(msg[3:],width),[])
                    index+=1
                    answer=ACK
                elif op==b"Q":
                    answer=b"R"+db.exchange(msg[1:])
                elif op==b"E":
                    selects=db.metrics["selects"]
                    db.db.close()
                    db=None
                    answer=ACK
                else:
                    raise ValueError(op)
                n=len(msg)+len(answer)+8
                target=(n*1_000_000_000+RATE-1)//RATE+(delay*1_000_000 if op==b"Q" else 0)
                actual+=service(target)
                planned+=target
                total_bytes+=n
                send(sock,answer)
                seen.append((msg,answer))
                if op==b"E":
                    pipe.send([selects,total_bytes,planned,actual,socket86.digest(seen)])
    pipe.close()


def run_one(sock,pipe,arm,delay,case,expected):
    records,oracle,_=case
    start=time.perf_counter_ns()
    plan=study.make(arm,32)
    remote=Remote(sock)
    remote.begin(delay)
    answers=[]
    meter=Counter()
    for words,calls in records:
        remote.write(words)
        plan.write(words)
        for q in calls:
            answers.append(study.lookup(plan,q,remote,True,meter))
    remote.end()
    total=time.perf_counter_ns()-start
    stats=pipe.recv()
    prepared=parent.version_for_delay(expected,delay)
    require(remote.frames==prepared and answers==oracle,"changed messages or ordered answers")
    require(stats[-1]==socket86.digest(prepared) and stats[0]==meter["sql"],"independent socket receipts")
    return [total,*stats]


def stable(label):
    return sha256(f"{SEED}/{label}".encode()).digest()


def schedule(sids):
    output=[]
    for rep in range(4):
        for sid,d in sorted(((s,d) for s in sids for d in (0,4)),key=lambda p:stable(f"order/{p[0]}/{p[1]}/{rep}")):
            first=sorted(range(4),key=lambda j:stable(f"arm/{sid}/{d}/{j}"))[:2]
            arms=ARMS if rep in first else tuple(reversed(ARMS))
            output.append([sid,d,list(arms)])
    return output


def save(name,data):
    path=HERE/name
    body=(json.dumps(data,sort_keys=True,indent=2 if path.suffix==".json" else None)+"\n").encode()
    with path.open("xb") as f:
        f.write(gzip.compress(body,mtime=0) if path.suffix==".gz" else body)


def frozen():
    paths=[Path(__file__),HERE/"PROTOCOL_RU.md", Path(parent.__file__), Path(socket86.__file__),
           HERE.parent/"timing/frames.json.gz",HERE.parent/"external/inputs.json.gz",
           HERE.parent/"pushdown/study.py",HERE.parent/"pushdown/wire.py"]
    return {p.relative_to(HERE.parent).as_posix():sha256(p.read_bytes()).hexdigest() for p in paths}


def evaluate(samples,bank,frames):
    ids=sorted(bank)
    projects=sorted({bank[s][2] for s in ids})
    groups=[projects.index(bank[s][2]) for s in ids]
    draws=np.random.default_rng(SEED).integers(len(projects),size=(10000,len(projects)))
    counts=np.bincount(groups)[draws].sum(axis=1)
    result={}
    for delay in (0,4):
        values={}
        expected={}
        totals={}
        for arm in ARMS:
            per=[]
            pred=[]
            waits=Counter()
            for s in ids:
                logs=samples[s][str(delay)][arm]
                require(len(logs)==4,"repetition count")
                ordered=parent.version_for_delay(frames[s][arm],delay)
                expected_bytes=sum(len(m)+len(r)+8 for m,r in ordered)
                nselects=sum(m[:1]==b"Q" for m,r in ordered)
                wait=sum(((len(m)+len(r)+8)*1_000_000_000+RATE-1)//RATE for m,r in ordered)+delay*1_000_000*nselects
                n=len(bank[s][1])
                require(n>0,"empty active task")
                for elapsed,sql,wire,planned,actual,receipt in logs:
                    require(sql==nselects and wire==expected_bytes and planned==wait and elapsed>=actual>=planned,"service meter")
                    require(receipt==socket86.digest(ordered),"client/server transcript")
                    waits.update(target_ns=planned,observed_ns=actual)
                per.append(statistics.median(r[0] for r in logs)/n/1000)
                pred.append(wait/n/1000)
                waits.update(bytes_per_panel=expected_bytes,queries_per_panel=nselects)
            values[arm]=np.array(per)
            expected[arm]=np.array(pred)
            totals[arm]=dict(waits)
        diff=values[ARMS[0]]-values[ARMS[1]]
        bs=np.bincount(groups,weights=diff)[draws].sum(axis=1)/counts
        result[str(delay)]={"mean_us":{a:float(v.mean()) for a,v in values.items()},
            "hybrid_minus_intern_us":float(diff.mean()),"ci95":np.quantile(bs,[.025,.975]).tolist(),
            "rate_model_us":float((expected[ARMS[0]]-expected[ARMS[1]]).mean()),
            "lower":int(sum(diff<0)),"higher":int(sum(diff>0)),"totals":totals}
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    bank=parent.cases()
    frames=parent.load_frames()
    order=schedule(sorted(bank))
    if args.collect:
        require(not (HERE/"samples.json.gz").exists(),"historical measurements exist")
        samples={s:{str(d):{a:[] for a in ARMS} for d in (0,4)} for s in bank}
        socket86.serve=serve
        with socket86.connection() as (sock,pipe,pid):
            s=next(k for k in sorted(bank) if len(bank[k][1])>5)
            for a in ARMS:
                for d in (0,4):
                    run_one(sock,pipe,a,d,bank[s],frames[s][a])
            print("Timed series started",flush=True)
            for s,d,arms in order:
                for a in arms:
                    samples[s][str(d)][a].append(run_one(sock,pipe,a,d,bank[s],frames[s][a]))
        result=evaluate(samples,bank,frames)
        save("samples.json.gz",samples)
        save("order.json.gz",order)
        save("machine.json",dict(os=platform.platform(),cpu=os.getenv("PROCESSOR_IDENTIFIER"),sql=sqlite3.sqlite_version,
             optimize=sys.flags.optimize,python=sys.version,processes=[os.getpid(),pid],dependencies=frozen()))
        save("results.json",result)
    else:
        host=study.read(HERE/"machine.json")
        require(host["dependencies"]==frozen() and len(set(host["processes"]))==2,"machine receipt")
        require(study.read(HERE/"order.json.gz")==order,"schedule")
        result=evaluate(study.read(HERE/"samples.json.gz"),bank,frames)
        require(study.read(HERE/"results.json")==result,"statistical reproduction")
    print({k:(v["hybrid_minus_intern_us"],v["ci95"],v["rate_model_us"]) for k,v in result.items()})

if __name__=="__main__":
    main()
