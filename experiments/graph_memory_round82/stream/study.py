"""Freeze online answers, measure complete sessions, or verify archived timings without a new benchmark."""
import argparse
from collections import Counter, defaultdict
import ctypes
import gc
import gzip
from hashlib import sha256
from itertools import permutations
import json
from math import ceil, lcm
import os
from pathlib import Path
import platform
from random import Random
from statistics import mean, median
import sys
from time import perf_counter_ns
import tracemalloc

from engine import Meter, PLANS, session

HERE = Path(__file__).resolve().parent
R71 = HERE.parents[1] / "graph_memory_round71"
SOURCES = {"3":"next_read_external","4":"next_read_replication"}


def load(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def write(path,value):
    raw = (json.dumps(value,separators=(",",":"),sort_keys=True)+"\n").encode()
    with path.open("xb") as f:
        f.write(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


def archive():
    cases = {}
    hashes = {}
    for run,name in SOURCES.items():
        episodes = R71 / name / "episodes.json.gz"
        hashes[run] = sha256(episodes.read_bytes()).hexdigest()
        assert hashes[run] == load(episodes.parent/"source.json")["files"][episodes.name]
        for sid,episode in sorted(load(episodes).items()):
            search = episode["search"]
            ends = [row[1] for row in search]
            assert ends == sorted(set(ends))
            events = [tuple(row[3]) for row in search]
            assert all(p and len(p)==len(set(p)) and all(type(x) is int and x>=0 for x in p) for p in events)
            cases[run+"-"+sid] = (run,episode["task"],events)
    return cases,hashes


def forecast(cases):
    output = {}
    for uid,(run,task,events) in cases.items():
        answers = {name:[list(t) for t in session(plan,events)] for name,plan in PLANS.items()}
        output[uid] = dict(run=run,task=task,answers=answers)
    return output


def judge(events):
    """Rebuild from the complete prefix with exact integers and the event/within-event tie rule."""
    outputs = []
    for end in range(1,len(events)+1):
        prefix = events[:end]
        denominator = lcm(*(len(event) for event in prefix))
        total,tag = Counter(),{}
        for i,event in enumerate(prefix):
            for pos,p in enumerate(event):
                total[p] += denominator//len(event)
                tag[p] = i,-pos
        outputs.append(sorted(total,key=lambda p:(total[p],tag[p]),reverse=True)[:3])
    return outputs


def fixtures():
    examples = [[(7,)],[(7,8),(8,7)],[(9,1,3,7),(2,9),(5,8,7),(3,4,0,1,6),(5,)],
                [(9,2,4,1,8),(1,3,4,6,9),(9,2,4,1,8),(5,),(7,),(11,)]]
    rng = Random(820415)
    for _ in range(180):
        examples.append([tuple(rng.sample(range(16),rng.randrange(1,10))) for _ in range(rng.randrange(1,17))])
    for events in examples:
        expected = judge(events)
        for plan in PLANS.values():
            assert [list(t) for t in session(plan,events)] == expected


def audit(cases,sealed):
    fixtures()
    assert sealed.keys() == cases.keys()
    rows = {}
    for uid,(run,task,events) in cases.items():
        expected = judge(events)
        record = sealed[uid]
        assert record["run"]==run and record["task"]==task and set(record["answers"])==set(PLANS)
        measured = {}
        for name,plan in PLANS.items():
            assert record["answers"][name] == expected
            assert [list(t) for t in session(plan,events)] == expected
            meter = Meter()
            computed = session(plan,events,meter)
            assert [list(t) for t in computed] == expected
            assert meter.ops["new_mentions"] == sum(map(len,events)) and meter.ops["output_frame"] == len(events)
            measured[name] = meter.report()
        rows[uid] = dict(run=run,task=task,events=len(events),mentions=sum(map(len,events)),plans=measured)
    return rows


def affinity(cpu=0):
    if hasattr(os,"sched_getaffinity"):
        available = sorted(os.sched_getaffinity(0))
        chosen = cpu if cpu in available else available[0]
        os.sched_setaffinity(0,{chosen})
    elif os.name=="nt":
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32",use_last_error=True)
        mask_type = ctypes.c_size_t
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        proc = kernel.GetCurrentProcess()
        kernel.GetProcessAffinityMask.argtypes = [wintypes.HANDLE,ctypes.POINTER(mask_type),ctypes.POINTER(mask_type)]
        kernel.SetProcessAffinityMask.argtypes = [wintypes.HANDLE,mask_type]
        process,system = mask_type(),mask_type()
        if not kernel.GetProcessAffinityMask(proc,ctypes.byref(process),ctypes.byref(system)):
            raise ctypes.WinError(ctypes.get_last_error())
        available = [i for i in range(process.value.bit_length()) if process.value & (1<<i)]
        chosen = cpu if cpu in available else available[0]
        if not kernel.SetProcessAffinityMask(proc,1<<chosen):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        raise RuntimeError("CPU affinity unavailable for benchmark.")
    return chosen,available


def schedule(rng):
    orders = list(permutations(PLANS))*2
    rng.shuffle(orders)
    return orders


def interval(plan,events,repeats):
    start = perf_counter_ns()
    for _ in range(repeats):
        session(plan,events)
    return perf_counter_ns()-start


def allocation_peak(plan,events):
    # Input objects were decoded before tracing. Retain all delivered answer tuples as in the timed entry point.
    gc.collect()
    tracemalloc.start()
    try:
        result = session(plan,events)
        peak = tracemalloc.get_traced_memory()[1]
        assert len(result)==len(events)
    finally:
        tracemalloc.stop()
    return peak


def measure(cases,hashes):
    chosen,available = affinity()
    rng = Random(820416)
    rows = {}
    for uid,(_,_,events) in cases.items():
        for plan in PLANS.values():
            session(plan,events)
        probe = {name:interval(plan,events,4) for name,plan in PLANS.items()}
        repeats = min(48,max(4,ceil(8_000_000/min(probe.values()))))
        times = {key:[] for key in PLANS}
        orders = schedule(rng)
        for order in orders:
            for name in order:
                times[name].append(interval(PLANS[name],events,repeats))
        peaks = {name:allocation_peak(plan,events) for name,plan in PLANS.items()}
        rows[uid] = dict(calibration_4=probe,repeats=repeats,blocks_ns=times,python_peak=peaks)
    return dict(cpu=chosen,available=available,python=platform.python_version(),platform=platform.platform(),
                timer="perf_counter_ns",schedule_seed=820416,bootstrap_seed=820417,inputs=hashes,rows=rows)


def paired(task_rows,control,treatment):
    differences = [row[treatment]-row[control] for _,row in sorted(task_rows.items())]
    random = Random(820417)
    n = len(differences)
    boot = sorted(sum(random.choices(differences,k=n))/n for _ in range(10000))
    return dict(delta_us=mean(differences),ci_us=[boot[int((len(boot)-1)*q)] for q in (.025,.975)],
                faster=sum(x<0 for x in differences),slower=sum(x>0 for x in differences),
                equal=sum(x==0 for x in differences))


def summarize(audited,timing):
    rows = timing["rows"]
    assert rows.keys()==audited.keys()
    rng = Random(timing["schedule_seed"])
    for uid in audited:
        order = schedule(rng)
        assert len(order)==12 and len(set(order))==6
        sample = rows[uid]
        assert sample["repeats"]==min(48,max(4,ceil(8_000_000/min(sample["calibration_4"].values()))))
        assert all(len(times)==12 and min(times)>0 for times in sample["blocks_ns"].values())
    panels = {}
    for panel in SOURCES:
        task_cost = defaultdict(Counter)
        queries = Counter()
        plans = {}
        for name in PLANS:
            ops,reads,writes = Counter(),Counter(),Counter()
            peak_state,peak_scratch,peak_python = [],[],[]
            for uid,row in audited.items():
                if row["run"] != panel:
                    continue
                task = row["task"]
                if name == "Replay":
                    queries[task] += row["events"]
                sample = rows[uid]
                task_cost[task][name] += median(sample["blocks_ns"][name])/sample["repeats"]/1000
                account = row["plans"][name]
                ops.update(account["ops"])
                reads.update(account["reads"])
                writes.update(account["writes"])
                peak_state.append(account["peak_state"])
                peak_scratch.append(account["peak_with_scratch"])
                peak_python.append(sample["python_peak"][name])
            plans[name] = dict(operations=dict(ops),reads=dict(reads),writes=dict(writes),
                               bytes_read=sum(reads.values()),bytes_written=sum(writes.values()),
                               peak_state=max(peak_state),peak_with_scratch=max(peak_scratch),
                               python_peak_max=max(peak_python),python_peak_median=median(peak_python))
        per_task = {t:{n:c[n]/queries[t] for n in PLANS} for t,c in task_cost.items() if queries[t]}
        for name in PLANS:
            plans[name]["us_per_query_task_mean"] = mean(row[name] for row in per_task.values())
        selected = [k for k,v in audited.items() if v["run"]==panel]
        panels[panel] = dict(sessions=len(selected),tasks=len(per_task),queries=sum(queries.values()),
                             mentions=sum(audited[k]["mentions"] for k in selected),plans=plans,
                             frontier_minus_global=paired(per_task,"Global","Frontier"),
                             global_minus_replay=paired(per_task,"Replay","Global"))
    return panels


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    for action in ("forecast","measure","verify"):
        mode.add_argument("--"+action,action="store_true")
    cli.add_argument("--out",type=Path,help="new output directory for an independent timing run")
    args = cli.parse_args()
    if args.out is not None and not args.measure:
        cli.error("--out is for a new --measure run")
    output = args.out or HERE
    names = ("counts.json.gz","times.json.gz","results.json")
    if args.measure and any((output/name).exists() for name in names):
        cli.error("timing outputs already exist; select a new directory with --out")
    cases,hashes = archive()
    path = HERE/"forecasts.json.gz"
    if args.forecast:
        write(path,dict(inputs=hashes,rows=forecast(cases)))
        print(len(cases),"sessions sealed",sha256(path.read_bytes()).hexdigest())
        return
    sealed = load(path)
    assert hashes == sealed["inputs"]
    audited = audit(cases,sealed["rows"])
    if args.measure:
        output.mkdir(exist_ok=True,parents=True)
        measured = measure(cases,hashes)
        result = summarize(audited,measured)
        write(output/names[0],audited)
        write(output/names[1],measured)
        write(output/names[2],result)
    else:
        assert audited == load(HERE/"counts.json.gz")
        measured = load(HERE/"times.json.gz")
        assert measured["inputs"] == hashes
        result = summarize(audited,measured)
        assert result == load(HERE/"results.json")
    for panel,r in result.items():
        print(panel,r["sessions"],r["queries"],r["frontier_minus_global"])


if __name__=="__main__":
    main()
