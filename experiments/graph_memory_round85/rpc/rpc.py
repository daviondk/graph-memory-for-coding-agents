"""Causal coding-memory archive replay over a persistent, measured TCP connection."""
import argparse
from contextlib import contextmanager
import gzip
from hashlib import sha256
from itertools import permutations
import json
import multiprocessing as mp
import os
from pathlib import Path
import socket
import statistics
import subprocess
import sys
import time

import numpy as np
from boot import ARMS,HERE,bank,make,previous,timing
from transport import ACK,Remote,receive,require,send,serve

SEED=850918
CONDS=(0,4)
def load(name):
    b=(HERE/name).read_bytes()
    return json.loads(gzip.decompress(b) if name.endswith(".gz") else b)
def save(name,obj,check=False):
    if check:
        require(obj==load(name),name)
        return
    b=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    with (HERE/name).open("xb") as f:
        f.write(gzip.compress(b,mtime=0) if name.endswith(".gz") else b)
def key(s):
    return sha256((str(SEED)+"|"+s).encode()).hexdigest()
def hashes():
    return {f:sha256((HERE/f).read_bytes()).hexdigest() for f in ("PROTOCOL_RU.md","boot.py","rpc.py","transport.py")}
@contextmanager
def connection():
    ctx=mp.get_context("spawn")
    inbox,out=ctx.Pipe(duplex=False)
    proc=ctx.Process(target=serve,args=(out,))
    proc.start()
    out.close()
    s=None
    try:
        require(inbox.poll(45),"server startup timed out")
        s=socket.create_connection(inbox.recv(),timeout=60)
        s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        yield s,inbox,proc.pid
        send(s,b"X")
        require(receive(s)==ACK,"server did not stop cleanly")
    finally:
        if s is not None:
            s.close()
        proc.join(5)
        if proc.is_alive():
            proc.terminate()
            proc.join()
        inbox.close()
    require(proc.exitcode==0,("archive process exit",proc.exitcode))

def fixture(sock,pipe):
    row=(4,13,121,57,108)
    receipts=[]
    for delay in CONDS:
        remote=Remote(sock)
        remote.begin("Fused",delay)
        remote.write(row)
        found=remote.query(13)
        missing=remote.query(1000)
        remote.end()
        r=pipe.recv()
        require(found==[(bytes(8),previous.raw(row))] and missing==[] and r["selects"]==2,"transport fixture")
        require(remote.wire==r["wire"] and all(n>=delay*1_000_000 for n in r["sleeps"]),"wrong delay")
        receipts.append(r["wire"])
    require(receipts[0]==receipts[1],"delay changed wire representation")

def expected_output(records):
    old=[]
    answers=[]
    for words,qs in records:
        old.append(words)
        for q in qs:
            answers.append([(i,row) for i,row in enumerate(old) if q in row])
    return answers

def run(sock,pipe,arm,records,delay,oracle=None):
    begin=time.perf_counter_ns()
    plan,mode=make(arm)
    remote=Remote(sock)
    remote.begin(mode,delay)
    n=0
    for words,queries in records:
        remote.write(words)
        plan.write(words)
        for q in queries:
            out=plan.read(q,remote)
            if oracle is not None:
                require(out==oracle[n],"answer differs from literal history")
            n+=1
    remote.end()
    elapsed=time.perf_counter_ns()-begin
    receipt=pipe.recv()
    sleeps=receipt.pop("sleeps")
    require(receipt["wire"]==remote.wire and receipt["selects"]==plan.metrics["sql"]==len(remote.query_ns)==len(sleeps),"peer counters")
    require(n==plan.metrics["reads"] and receipt["rows"]==plan.metrics["rows"] and receipt["blob"]==plan.metrics["blob"],"encoded row counters")
    require(all(v>=delay*1_000_000 for v in sleeps) and all(0<=a<=b for a,b in zip(sleeps,remote.query_ns)),"server delay escaped query")
    receipt.update(reads=n,peak_client=plan.metrics["peak_client"])
    return [elapsed,remote.query_ns,sleeps],receipt

def preflight(sock,pipe,rows):
    fixture(sock,pipe)
    refs=timing.prior.transfer_io.read(timing.prior.HERE/"task_metrics.json.gz")
    ledger={}
    for sid,(_,_,_,records) in rows.items():
        answers=expected_output(records)
        ledger[sid]={}
        for name in ARMS:
            _,rec=run(sock,pipe,name,records,0,answers)
            ref=refs[sid]["methods"][name]
            for x,y in (("selects","sql"),("reads","reads"),("rows","rows"),("blob","blob"),("peak_client","peak_client")):
                require(rec[x]==ref.get(y,0),(sid,name,x))
            ledger[sid][name]=rec
    return ledger

def schedule(rows):
    orders=list(permutations(ARMS))
    blocks=[(s,d) for s in rows for d in CONDS]
    by_pair={(s,d):sorted(orders,key=lambda p:key(f"{s}/{d}/{'/'.join(p)}")) for s,d in blocks}
    for r in range(6):
        for s,d in sorted(blocks,key=lambda b:key(f"{r}/{b[0]}/{b[1]}")):
            yield r,s,d,by_pair[s,d][r]

def measure():
    require(not (HERE/"times.json.gz").exists(),"historical timing exists")
    rows=bank()
    with connection() as (sock,pipe,pid):
        ledger=preflight(sock,pipe,rows)
        print("Verified 198 sessions and all actual completions over TCP before measuring.",flush=True)
        sample=next(r[3] for _,r in sorted(rows.items()) if any(q for _,q in r[3]))
        for delay in CONDS:
            for name in ARMS:
                run(sock,pipe,name,sample,delay)
        machine=timing.hw()
        machine.update(client_pid=os.getpid(),server_pid=pid,hashes=hashes(),upstream_hashes=timing.inputs_hashes())
        raw={s:{str(d):{n:[] for n in ARMS} for d in CONDS} for s in rows}
        for rep,s,delay,order in schedule(rows):
            for name in order:
                obs,rec=run(sock,pipe,name,rows[s][3],delay)
                require(rec==ledger[s][name],(s,name,"nondeterministic content"))
                raw[s][str(delay)][name].append(obs)
    save("machine.json",machine)
    save("wire.json.gz",ledger)
    save("times.json.gz",raw)
    save("results.json",summarize(rows,ledger,raw))
    print("Both processes exited the timing loop; all six orders per session and condition completed.",flush=True)

def calculate_wire(records,receipt):
    n=len(records)
    queries=receipt["selects"]
    required={"B":[1,7,5],"E":[1,5,5]}
    if n:
        required["W"]=[n,sum(7+(len(w)*52+7)//8 for w,_ in records),5*n]
    if queries:
        required["Q"]=[queries,12*queries,9*queries+12*receipt["rows"]+receipt["blob"]]
    require(required==receipt["wire"],"independent wire length reconstruction")
    return required

def summarize(rows,ledger,raw):
    require(set(rows)==set(ledger)==set(raw),"session coverage")
    report={}
    for panel in ("Spring2","Spring3"):
        ss=sorted(s for s,r in rows.items() if r[0]==panel)
        reads={s:sum(len(q) for _,q in rows[s][3]) for s in ss}
        active=[s for s in ss if reads[s]]
        projects=sorted({rows[s][2] for s in active})
        group=[projects.index(rows[s][2]) for s in active]
        draw=np.random.default_rng(SEED).integers(len(projects),size=(10000,len(projects)))
        wire={}
        for name in ARMS:
            totals={op:[0,0,0] for op in "BWQE"}
            rows_n=blobs=0
            for s in ss:
                rec=ledger[s][name]
                require(rec["reads"]==reads[s] and rec["writes"]==len(rows[s][3]),(s,name))
                fields=calculate_wire(rows[s][3],rec)
                for op,values in fields.items():
                    totals[op]=[a+b for a,b in zip(totals[op],values)]
                rows_n+=rec["rows"]
                blobs+=rec["blob"]
            wire[name]=dict(frames=totals,returned_rows=rows_n,blob=blobs,bytes=sum(sum(v[1:]) for v in totals.values()),
                            query_bytes=sum(totals["Q"][1:]),write_bytes=sum(totals["W"][1:]))
        delays={}
        for d in CONDS:
            methods={}
            means={}
            for name in ARMS:
                per={}
                q_ns=[]
                sleep_ns=[]
                for s in ss:
                    obs=raw[s][str(d)][name]
                    sql=ledger[s][name]["selects"]
                    require(len(obs)==6 and all(t>0 and len(q)==len(slp)==sql and sum(q)<=t and
                        all(0<=x<=y for x,y in zip(slp,q)) and all((v==0 if d==0 else v>=d*1_000_000) for v in slp) for t,q,slp in obs),"timing integrity")
                    per[s]=statistics.median(t for t,_,_ in obs)/1000
                    q_ns.extend(y for _,q,_ in obs for y in q)
                    sleep_ns.extend(y for _,_,slp in obs for y in slp)
                means[name]=np.array([per[s]/reads[s] for s in active])
                methods[name]=dict(mean_us=float(means[name].mean()),p95_us=float(np.quantile(means[name],.95)),
                     overall_us=sum(per.values())/sum(reads.values()),observed_queries=len(q_ns),
                     rpc_p50_us=float(np.quantile(q_ns,.5))/1000,rpc_p95_us=float(np.quantile(q_ns,.95))/1000,
                     server_sleep_p50_us=float(np.quantile(sleep_ns,.5))/1000,server_sleep_p95_us=float(np.quantile(sleep_ns,.95))/1000)
            contrasts={}
            for name in ARMS[1:]:
                diff=means[ARMS[0]]-means[name]
                boot=np.bincount(group,weights=diff)[draw].sum(axis=1)/np.bincount(group)[draw].sum(axis=1)
                contrasts[name]=dict(delta_us=float(diff.mean()),ci95=np.quantile(boot,[.025,.975]).tolist(),wins=int((diff<0).sum()),
                                    ties=int((diff==0).sum()),losses=int((diff>0).sum()))
            delays[str(d)]=dict(methods=methods,hybrid_minus=contrasts)
        report[panel]=dict(sessions=len(ss),active=len(active),projects=len(projects),reads=sum(reads.values()),
                          writes=sum(len(rows[s][3]) for s in ss),delays=delays,wire=wire)
    return report

def verify(over_tcp=False):
    rows=bank()
    machine=load("machine.json")
    require(machine["hashes"]==hashes() and machine["upstream_hashes"]==timing.inputs_hashes(),"source hashes")
    require(machine["client_pid"]!=machine["server_pid"] and machine["opt"]==1,"process separation")
    ledger=load("wire.json.gz")
    if over_tcp:
        with connection() as (sock,pipe,_):
            require(preflight(sock,pipe,rows)==ledger,"physical peer replay")
    else:
        refs=timing.prior.transfer_io.read(timing.prior.HERE/"task_metrics.json.gz")
        for s in ledger:
            for arm,r in ledger[s].items():
                m=refs[s]["methods"][arm]
                require(all(r[k]==m.get(k if k!="selects" else "sql",0) for k in ("blob","rows","reads","selects","peak_client")),"hybrid ledger")
    save("results.json",summarize(rows,ledger,load("times.json.gz")),True)
    print("Verified auditable TCP bytes, raw client and server times, and both panels.",flush=True)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    g=cli.add_mutually_exclusive_group(required=True)
    for act in ("measure","verify","tcp-verify","worker-measure","worker-verify","worker-tcp"):
        g.add_argument("--"+act,action="store_true")
    args=cli.parse_args()
    if args.worker_measure or args.worker_verify or args.worker_tcp:
        require(sys.flags.optimize==1 and os.environ.get("PYTHONHASHSEED")==str(SEED),"worker settings")
        measure() if args.worker_measure else verify(args.worker_tcp)
    else:
        env=dict(os.environ,PYTHONHASHSEED=str(SEED))
        flag="--worker-measure" if args.measure else "--worker-tcp" if args.tcp_verify else "--worker-verify"
        subprocess.run([sys.executable,"-B","-O",str(Path(__file__)),flag],env=env,check=True)

