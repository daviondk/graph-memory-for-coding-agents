"""Paired timing plus all-window bitwise differential validation."""
from collections import Counter, defaultdict
from hashlib import sha256
from statistics import median
from time import perf_counter_ns
import platform
import random
import sys
import winreg
from operators import METHODS, bitmap, masks, sort_or_cohort
from select_bitmap import HERE
from panel import policies,read,save,windows


def q95(values):
    seq=sorted(values)
    i=(len(seq)-1)*.95
    return seq[int(i)] + (seq[min(len(seq)-1,int(i)+1)]-seq[int(i)])*(i-int(i))


def audit(check):
    totals=Counter()
    digest=sha256()
    for w in windows():
        for mode,f,gs in policies(w):
            maps=bitmap(w["events"],f,gs)
            oracle=sort_or_cohort(w["events"],f,gs,False)
            assert maps==oracle
            worlds=1<<len(gs)
            seen=0
            for p,bits in maps.items():
                assert not bits & seen
                seen |= bits
                digest.update(bits.to_bytes((worlds+7)//8,"little"))
            totals.update(windows=1,worlds=worlds,addresses=len(maps),second_exists=seen.bit_count(),
                          reachable=sum(bool(x) for x in maps.values()))
    save(HERE/"audit.json",dict(totals=totals,bitmaps_sha256=digest.hexdigest()),check)
    print(totals)


def schedule(roster):
    rng=random.Random(73403)
    jobs=[(r,k) for r in roster for k in METHODS]
    for phase in range(6):
        rng.shuffle(jobs)
        yield from ((phase,r,k) for r,k in jobs)


def summarize(rows,roster):
    by=defaultdict(list)
    for r in rows:
        by[(r["band"],r["method"],r["key"])].append(r)
    result={}
    for band in sorted({r["band"] for r in roster}):
        for method in METHODS:
            group=[rs for (b,m,_),rs in by.items() if b==band and m==method]
            times=[median(r["build_ns"] for r in rs)/1000 for rs in group]
            lookups=[median(r["lookup_ns_each"] for r in rs) for rs in group]
            assert all(len(rs)==5 for rs in group)
            result[f"{band}/{method}"]=dict(n=len(group), build_us=[round(median(times),2),round(q95(times),2)],
                                          lookup_ns=round(median(lookups),2),
                                          packed_bytes=sum(rs[0]["bytes"] for rs in group))
    return result


def time_panel(check):
    roster=read(HERE/"roster.json.gz")
    if check:
        rows=read(HERE/"raw.json.gz")
        assert [(r["phase"],r["key"],r["method"]) for r in rows]==[
            (phase,r["key"],m) for phase,r,m in schedule(roster) if phase]
    else:
        expected={r["key"]:sort_or_cohort(r["events"],r["fixed"],r["groups"],False) for r in roster}
        rows=[]
        for phase,r,m in schedule(roster):
            begin=perf_counter_ns()
            maps=METHODS[m](r["events"],r["fixed"],r["groups"])
            end=perf_counter_ns()
            assert maps==expected[r["key"]]
            names=sorted(maps)
            samples=names*16
            t=perf_counter_ns()
            hits=sum(bool(maps[p]) for p in samples)
            elapsed=perf_counter_ns()-t
            assert hits==16*sum(bool(b) for b in maps.values())
            worlds=1<<len(r["groups"])
            if phase:
                rows.append(dict(phase=phase,key=r["key"],method=m,band=r["band"],build_ns=end-begin,
                           lookup_ns_each=elapsed/len(samples),bytes=len(maps)*((worlds+7)//8)))
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu=winreg.QueryValueEx(key,"ProcessorNameString")[0].strip()
        save(HERE/"environment.json",dict(cpu=cpu,platform=platform.platform(),python=platform.python_version(),
             hashes={f:sha256((HERE/f).read_bytes()).hexdigest() for f in ("operators.py","study_bitmap.py","roster.json.gz")}))
        save(HERE/"raw.json.gz",rows)
    summary=summarize(rows,roster)
    save(HERE/"summary.json",summary,check)
    for k,v in summary.items():
        print(k,v)


if __name__=="__main__":
    check="--verify" in sys.argv
    audit(check)
    time_panel(check)
