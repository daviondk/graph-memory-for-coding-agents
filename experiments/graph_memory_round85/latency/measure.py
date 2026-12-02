"""Run in the agreed quiet window. Output files are never overwritten."""
import argparse
from datetime import datetime, timezone
import gc
import hashlib
import os
from pathlib import Path
import platform
import sqlite3
import sys
import time

from engine import Archive, HERE
from reference import load_tasks, store
from schedule import NAMES, ORDERS, schedule


def onesession(mode, rows, phase):
    clock=time.perf_counter_ns
    if phase=="stream":
        begin=clock()
    archive=Archive(mode)
    times=[]
    answers=[]
    try:
        for words,calls in rows:
            archive.append(words)
            for _,q in calls:
                if phase=="stream" or phase=="warm":
                    answers.append(archive.read(q))
                elif phase=="query":
                    start=clock()
                    found=archive.read(q)
                    times.append(clock()-start)
                    answers.append(found)
                else:
                    archive.read(q)
                    start=clock()
                    for _ in range(8):
                        found=archive.read(q)
                    times.append(clock()-start)
                    answers.append(found)
    finally:
        archive.close()
    if phase=="stream":
        times=clock()-begin
    return times,answers


def hashes():
    return {f:hashlib.sha256((HERE/f).read_text(encoding="utf-8-sig").encode()).hexdigest() for f in
            ("PROTOCOL_RU.md","engine.py","reference.py","schedule.py","measure.py")}


def stamp():
    return datetime.now(timezone.utc).isoformat()


def cpu_name():
    if os.name!="nt":
        return platform.processor() or platform.machine()
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
        return winreg.QueryValueEx(k,"ProcessorNameString")[0].strip()


def measure(target):
    import psutil
    outputs=["measurements.json.gz","catalog.json.gz","environment.json"]
    target.mkdir(parents=True,exist_ok=True)
    if any((target/f).exists() for f in outputs):
        raise SystemExit("Use an empty output directory; an existing measurement is preserved.")
    proc=psutil.Process()
    allowed=proc.cpu_affinity()
    if 0 not in allowed:
        raise SystemExit("The registered CPU 0 is unavailable.")
    proc.cpu_affinity([0])
    table, catalog=load_tasks()
    for rows, expected in table.values():
        for name in NAMES:
            assert onesession(name,rows,"warm")[1]==expected
    gc.collect()
    gc.disable()
    try:
        environment=dict(start_utc=stamp(),affinity=proc.cpu_affinity(),available=allowed,
                         processor=cpu_name(),logical=psutil.cpu_count(),physical=psutil.cpu_count(logical=False),
                         python=sys.version,platform=platform.platform(),sqlite=sqlite3.sqlite_version,
                         perf_counter=vars(time.get_clock_info("perf_counter")),gc_enabled=gc.isenabled(),
                         implementation_hashes=hashes(),order="consecutive three methods, repeated six permutations",
                         cpu_times_start=[v._asdict() for v in psutil.cpu_times(percpu=True)])
        raw=[]
        wall_start=time.perf_counter()
        cpu_start=time.process_time()
        for rep,key,phase,order in schedule(catalog):
            rows,expected=table[key]
            block=[]
            for name in ORDERS[order]:
                times,actual=onesession(name,rows,phase)
                if actual!=expected:
                    raise ValueError(f"Incorrect timed answer {rep}, {key}, {phase}, {name}")
                block.append(times)
            raw.append([rep,key,phase,order,block])
        environment.update(elapsed_sec=time.perf_counter()-wall_start,process_cpu_sec=time.process_time()-cpu_start,
                           end_utc=stamp(),cpu_times_end=[v._asdict() for v in psutil.cpu_times(percpu=True)])
    finally:
        gc.enable()
        proc.cpu_affinity(allowed)
    store(target/outputs[0],raw)
    store(target/outputs[1],catalog)
    store(target/outputs[2],environment)
    print("Saved",len(raw),"paired task blocks with verified complete answers to",target)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,required=True)
    measure(cli.parse_args().out)


