"""Replay both +32 predicate clients over TCP, time every session and audit every frame."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sqlite3
import statistics
import subprocess
import sys
import time

import numpy as np

from socket86 import HERE, PUSH, Remote, connection, require, study, previous
from wire import parse_rows

SEED = 860933
ARMS = ("HybridLRU", "InternPool")
DELAYS = (0, 4)
REPS = 6


def read(name):
    return study.read(HERE / name)


def save(name, value):
    body = (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()
    with (HERE/name).open("xb") as f:
        f.write(gzip.compress(body, mtime=0) if name.endswith(".gz") else body)


def key(label):
    return sha256((str(SEED)+"|"+label).encode()).hexdigest()


def schedule(sids):
    blocks = [(sid, delay) for sid in sids for delay in DELAYS]
    order = {}
    for sid, delay in blocks:
        reverse = sorted(range(REPS), key=lambda r:key(f"reverse/{sid}/{delay}/{r}"))[:REPS//2]
        order[sid,delay] = [list(reversed(ARMS)) if r in reverse else list(ARMS) for r in range(REPS)]
    return [[r,sid,delay,order[sid,delay][r]] for r in range(REPS)
            for sid,delay in sorted(blocks, key=lambda x:key(f"block/{r}/{x[0]}/{x[1]}"))]


def hashes():
    return {p.relative_to(HERE.parents[1]).as_posix():sha256(p.read_bytes()).hexdigest()
            for p in (HERE/"PROTOCOL_RU.md", HERE/"socket86.py", HERE/"measure.py",
                      PUSH/"wire.py", PUSH/"study.py", PUSH/"task_metrics_external.json.gz",
                      PUSH/"results_external.json", HERE.parent/"external/inputs.json.gz")}


def cases():
    cases = {}
    for panel,sid,task,project,records in study.stream(True):
        require(panel == "Spring4", "preselected external run")
        rows = [(tuple(w), tuple(q for step,q in calls)) for w,calls in records]
        history, answers = [], []
        for words, queries in rows:
            history.append(words)
            for q in queries:
                answers.append([(k,line) for k,line in enumerate(history) if q in line])
        cases[sid] = (rows,answers,project)
    return cases


def state_receipt(frames):
    count = Counter()
    for msg, res in frames:
        op = msg[:1].decode()
        count["all_bytes"] += len(msg) + len(res) + 8
        count[op+"_framed_bytes"] += len(msg) + len(res) + 8
        count[op+"_frames"] += 1
        if op == "Q":
            require(res[:1] == b"R", "result marker")
            actual = parse_rows(res[1:])
            count.update(sql=1, request=len(msg)-1, response=len(res)-1, rows=len(actual),
                         blob=sum(len(body) for k, body in actual))
    return dict(count)


def activate(sock,inbox,arm,delay,case):
    rows, oracle, _ = case
    begin = time.perf_counter_ns()
    plan = study.make(arm,32)
    remote = Remote(sock)
    remote.begin(delay)
    answers = []
    meter = Counter()
    for words,queries in rows:
        remote.write(words)
        plan.write(words)
        for q in queries:
            answers.append(study.lookup(plan,q,remote,True,meter))
    remote.end()
    total_ns = time.perf_counter_ns() - begin
    selects, sleeps, checksum, writes = inbox.recv()
    from socket86 import digest
    require(checksum == digest(remote.frames) and len(rows) == writes, "server/client transcript")
    require(answers == oracle, "incorrect exact ordered provenance")
    require(meter["sql"] == selects == len(sleeps) == len(remote.query_ns), "native SELECT count")
    require(all((t == 0 if delay == 0 else t >= delay*1_000_000) and t <= q
                for t,q in zip(sleeps,remote.query_ns)), "server wait outside timed round trip")
    receipt = state_receipt(remote.frames)
    require(all(receipt.get(f,0) == meter[f] for f in ("sql","request","response","blob","rows")),
            "R86 client meter against actual payload")
    return [total_ns,remote.query_ns,sleeps], remote.frames, receipt


def expected_ledgers():
    return study.read(PUSH / "task_metrics_external.json.gz")


def check_prior(ref,arm,receipt):
    expected = ref["costs"]["32"][arm]["pushdown"]
    require(all(expected.get(k,0) == receipt.get(k,0) for k in ("sql","request","response","blob","rows")),
            "R86 published per-task query workload")
    require(expected.get("wire",0) == receipt.get("request",0) + receipt.get("response",0), "inner wire bytes")


def register(sock, inbox, bank):
    known = expected_ledgers()
    wire = {}
    for sid, case in bank.items():
        expected = known["Spring4/"+sid]
        require(expected["reads"] == len(case[1]), "reference read denominator")
        wire[sid] = {}
        for arm in ARMS:
            _, frames, receipt = activate(sock,inbox,arm,0,case)
            check_prior(expected,arm,receipt)
            wire[sid][arm] = frames
    return wire


def version_for_delay(original,delay):
    first,result = original[0]
    require(first == b"B\x00", "canonical undelayed control frame")
    return [(b"B"+bytes([delay]),result),*original[1:]]


def encode_frames(ledger):
    return {sid:{arm:[[msg.hex(),reply.hex()] for msg,reply in frames]
                 for arm,frames in methods.items()} for sid, methods in ledger.items()}


def load_frames():
    return {sid:{arm:[(bytes.fromhex(m), bytes.fromhex(r)) for m,r in pairs]
                 for arm,pairs in d.items()} for sid,d in read("frames.json.gz").items()}


def stored_answers(bank):
    return {sid:[[[key,list(words)] for key,words in hit] for hit in case[1]] for sid,case in bank.items()}


def collect():
    paths = ("host.json", "times.json.gz", "frames.json.gz", "answers.json.gz", "schedule.json.gz", "results.json")
    require(all(not (HERE/p).exists() for p in paths), "historical measurement already exists")
    bank = cases()
    order = schedule(list(bank))
    times = {s:{str(d):{a:[] for a in ARMS} for d in DELAYS} for s in bank}
    with connection() as (sock,inbox,pid):
        ledger = register(sock,inbox,bank)
        warm = next(c for c in bank.values() if c[1] and any(len(w) >= 5 for w,q in c[0]))
        for delay in DELAYS:
            for arm in ARMS:
                activate(sock,inbox,arm,delay,warm)
        print("Verified both clients against all ordered answers and archived SQL counts. Starting timed repetitions.",flush=True)
        for rep,sid,delay,methods in order:
            for arm in methods:
                clocks,frames,receipt = activate(sock,inbox,arm,delay,bank[sid])
                require(frames == version_for_delay(ledger[sid][arm],delay), "packet changed in timed repetition")
                times[sid][str(delay)][arm].append(clocks)
        host = dict(cpu=os.environ.get("PROCESSOR_IDENTIFIER", "unknown"), cpu_count=os.cpu_count(),
                    os=platform.platform(), python=sys.version, sqlite=sqlite3.sqlite_version, numpy=np.__version__,
                    client_pid=os.getpid(), server_pid=pid, optimize=sys.flags.optimize, seed=SEED, hashes=hashes())
    results = summarize(bank,ledger,times)
    for path, obj in zip(paths,(host,times,encode_frames(ledger),stored_answers(bank),order,results)):
        save(path,obj)
    print(json.dumps(results["hybrid_minus_intern_us"], indent=2),flush=True)


def summarize(bank,ledger,times):
    require(set(bank) == set(ledger) == set(times), "session coverage")
    ids = sorted(bank)
    active = [sid for sid in ids if bank[sid][1]]
    projects = sorted({bank[s][2] for s in active})
    group = [projects.index(bank[s][2]) for s in active]
    draws = np.random.default_rng(SEED).integers(len(projects), size=(10000,len(projects)))
    denominators = np.bincount(group)[draws].sum(axis=1)
    report = dict(sessions=len(bank),active=len(active),projects=len(projects),
                  opens=sum(len(c[1]) for c in bank.values()), sources=sum(len(c[0]) for c in bank.values()),
                  returned=sum(len(a) for c in bank.values() for a in c[1]), reps=REPS,
                  wire={},methods={},hybrid_minus_intern_us={})
    known=expected_ledgers()
    previous_summary=study.read(PUSH/"results_external.json")["Spring4"]["budgets"]["32"]["totals"]
    for arm in ARMS:
        total=Counter()
        for sid in ids:
            receipt=state_receipt(ledger[sid][arm])
            check_prior(known["Spring4/"+sid],arm,receipt)
            total.update(receipt)
        prior=previous_summary[arm]["pushdown"]
        require(all(total[k]==prior[k] for k in ("sql","request","response","rows","blob")),"panel wire reconciliation")
        report["wire"][arm]=dict(total)
    for delay in DELAYS:
        means = {}
        report["methods"][str(delay)] = {}
        for arm in ARMS:
            per={}
            q_times,waits=[],[]
            for sid in ids:
                obs=times[sid][str(delay)][arm]
                require(len(obs)==REPS,"repetition count")
                selects=sum(req[:1]==b"Q" for req,_ in ledger[sid][arm])
                for ns,qs,ss in obs:
                    require(ns>0 and sum(qs)<=ns and len(qs)==len(ss)==selects and
                            all((x==0 if delay==0 else x>=delay*1_000_000) and x<=y for x,y in zip(ss,qs)),
                            "timed sample integrity")
                    waits.extend(ss)
                    q_times.extend(qs)
                per[sid]=statistics.median(x[0] for x in obs)/1000
            values=np.array([per[s]/len(bank[s][1]) for s in active])
            means[arm]=values
            report["methods"][str(delay)][arm]=dict(mean_us=float(values.mean()),
                pooled_us=sum(per.values())/report["opens"],p95_task_us=float(np.quantile(values,.95)),
                rpc_median_us=float(np.median(q_times))/1000,rpc_p95_us=float(np.quantile(q_times,.95))/1000,
                server_wait_median_us=float(np.median(waits))/1000)
        diff=means[ARMS[0]]-means[ARMS[1]]
        cluster=np.bincount(group,weights=diff)[draws].sum(axis=1)/denominators
        report["hybrid_minus_intern_us"][str(delay)]=dict(mean=float(diff.mean()),
            ci95=np.quantile(cluster,[.025,.975]).tolist(),lower=int((diff<0).sum()),
            tie=int((diff==0).sum()),higher=int((diff>0).sum()))
    return report


def verify(over_tcp):
    bank=cases()
    ledger=load_frames()
    host=read("host.json")
    require(host["hashes"]==hashes() and host["client_pid"]!=host["server_pid"] and host["optimize"]==1,
            "measured code and host")
    require(read("schedule.json.gz")==schedule(list(bank)) and read("answers.json.gz")==stored_answers(bank),
            "stored schedule and all answers")
    require(summarize(bank,ledger,read("times.json.gz"))==read("results.json"),"stored statistics")
    if over_tcp:
        with connection() as (sock,inbox,_):
            require(register(sock,inbox,bank)==ledger,"all archived packets from new server")
    print("Verified full TCP transcript, exact answers, raw times, counterbalanced schedule and project statistics.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    flags=cli.add_mutually_exclusive_group(required=True)
    for flag in ("measure","verify","tcp-verify","worker-measure","worker-verify","worker-tcp"):
        flags.add_argument("--"+flag,action="store_true")
    args=cli.parse_args()
    if args.worker_measure or args.worker_verify or args.worker_tcp:
        require(sys.flags.optimize==1 and os.environ.get("PYTHONHASHSEED")==str(SEED),"worker settings")
        collect() if args.worker_measure else verify(args.worker_tcp)
    else:
        flag="--worker-measure" if args.measure else "--worker-tcp" if args.tcp_verify else "--worker-verify"
        subprocess.run([sys.executable,"-B","-O",str(Path(__file__)),flag],
                       env=dict(os.environ,PYTHONHASHSEED=str(SEED)),check=True)
