"""End-to-end build time and separate fresh-process working set on a sealed roster."""
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from random import Random
from statistics import median
from time import perf_counter_ns
import gc
import json
import os
import platform
import struct
import subprocess
import sys

import psutil
from cohort_external import HERE, ROUND, read, save

sys.path.insert(0,str(ROUND/"bitmap"))
from operators import METHODS


def args(row):
    g=row["g"]
    return row["events"],1 << g,[1 << i for i in range(g)]


def fingerprint(maps, worlds):
    h=sha256()
    stride=(worlds+7)//8
    for p,bits in sorted(maps.items()):
        h.update(struct.pack("<I",p))
        h.update(bits.to_bytes(stride,"little"))
    return h.hexdigest()


def literal(events, active):
    score, latest = Counter(), {}
    for j,(d,row) in enumerate(events):
        if active >> j & 1:
            for i,p in enumerate(row):
                score[p]+=Fraction(1,d)
                latest[p]=(j,-i)
    ranked=sorted(score,key=lambda p:(score[p],latest[p]),reverse=True)
    return ranked[1] if len(ranked)>1 else None


def audit(row, maps):
    worlds=1 << row["g"]
    assert set(maps)=={p for _,seq in row["events"] for p in seq}
    covered=0
    for v in maps.values():
        assert v>=0 and v.bit_length()<=worlds and not covered&v
        covered |= v
    rng=Random(int(sha256(row["task"].encode()).hexdigest()[:16],16))
    masks={0,worlds-1,*rng.sample(range(worlds), min(64,worlds))}
    for mask in masks:
        result=[p for p,v in maps.items() if v>>mask&1]
        q=literal(row["events"], (1<<row["g"])|mask)
        assert result==([] if q is None else [q])
    return dict(sha256=fingerprint(maps,worlds),worlds=worlds,independent_masks=len(masks),
                logical_bytes=((worlds+7)//8)*len(maps),second_exists=covered.bit_count())


def peak():
    if os.name=="nt":
        return psutil.Process().memory_info().peak_wset
    import resource
    units=1 if sys.platform=="darwin" else 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * units


def worker(index, method):
    row=read(HERE/"roster.json.gz")[index]
    call=args(row)
    gc.collect()
    before = peak()
    maps = METHODS[method](*call)
    after = peak()
    # Dictionary plus distinct key/value objects immediately reachable from it.
    objects={id(obj):obj for pair in maps.items() for obj in pair}
    size=sys.getsizeof(maps)+sum(map(sys.getsizeof,objects.values()))
    return dict(peak_bytes=after, prior_peak_bytes=before, added_peak_bytes=max(0,after-before),
                python_output_bytes=size, sha256=fingerprint(maps,1<<row["g"]))


def run():
    roster=read(HERE/"roster.json.gz")
    # Tiny shared warmup, never included in the observed workload.
    for method in METHODS.values():
        method([(2,[1,2]),(2,[2,3])],2,[1])
    rng=Random(73082)
    raw=[]
    checks={}
    for phase in range(3):
        for row in roster:
            methods=list(METHODS)
            rng.shuffle(methods)
            params=args(row)
            target=row["task"]
            for method in methods:
                t=perf_counter_ns()
                mapped=METHODS[method](*params)
                elapsed=perf_counter_ns()-t
                result=audit(row,mapped) if target not in checks else None
                if result:
                    checks[target]=result
                assert fingerprint(mapped,1 << row["g"])==checks[target]["sha256"]
                raw.append(dict(phase=phase,task=target,method=method,elapsed_ns=elapsed))
                del mapped
    memory=[]
    for i,row in enumerate(roster):
        for method in METHODS:
            executable=[sys.executable,"-B",str(Path(__file__).resolve()),"--memory",str(i),method]
            w=json.loads(subprocess.check_output(executable, text=True))
            assert w["sha256"]==checks[row["task"]]["sha256"]
            memory.append(dict(task=row["task"],method=method,**w))
    save(HERE/"raw.json.gz",dict(times=raw,memory=memory,oracle=checks))
    cpu=platform.processor()
    if os.name=="nt":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            cpu=winreg.QueryValueEx(k,"ProcessorNameString")[0].strip()
    inputs=[HERE/"roster.json.gz",ROUND/"bitmap/operators.py",ROUND/"position/reach.py",
            ROUND.parent/"graph_memory_round72/slots/cohorts.py",ROUND.parent/"graph_memory_round72/slots/evaluate.py"]
    save(HERE/"machine.json",dict(cpu=cpu,python=platform.python_version(),platform=platform.platform(),
         psutil=psutil.__version__,repetitions=3,seed=73082,cores=psutil.cpu_count(),
         hashes={str(f.relative_to(ROUND.parent)).replace("\\","/"):sha256(f.read_bytes()).hexdigest() for f in inputs}))


def pct95(seq):
    vals=sorted(seq)
    i=.95*(len(vals)-1)
    return vals[int(i)]+(i-int(i))*(vals[min(len(vals)-1,int(i)+1)]-vals[int(i)])


def report(verify):
    raw=read(HERE/"raw.json.gz")
    cells=defaultdict(list)
    seq=[]
    roster=read(HERE/"roster.json.gz")
    rr=Random(73082)
    expected=[]
    for phase in range(3):
        for row in roster:
            names=list(METHODS)
            rr.shuffle(names)
            expected.extend((phase,row["task"],m) for m in names)
    assert [(r["phase"],r["task"],r["method"]) for r in raw["times"]]==expected
    for row in roster:
        task=row["task"]
        vals={k:median(r["elapsed_ns"]/1e6 for r in raw["times"] if r["task"]==task and r["method"]==k) for k in METHODS}
        best=min((k for k in METHODS if k!="bit_slices"),key=vals.get)
        usage={r["method"]:{k:r[k] for k in ("peak_bytes","added_peak_bytes","python_output_bytes")}
               for r in raw["memory"] if r["task"]==task}
        assert set(usage)==set(METHODS)
        res=raw["oracle"][task]
        r=dict(task=task,family=row["family"],g=row["g"],band=row["band"],files=row["files"],
               time_ms=vals,best_scalar=best,scalar_over_bits=vals[best]/vals["bit_slices"],memory=usage,**res)
        seq.append(r)
        cells[row["family"]+"/"+row["band"]].append(r)
    band_stats={}
    for b, cases in cells.items():
        ranked=[c["scalar_over_bits"] for c in cases]
        latencies = {m: [c["time_ms"][m] for c in cases] for m in METHODS}
        scalar_times = [c["time_ms"][c["best_scalar"]] for c in cases]
        band_stats[b]=dict(latencies_by_method_ms={m: {"p50": median(v), "p95": pct95(v) if len(v)>=4 else None} for m,v in latencies.items()},
                           scalar_ms_p95=pct95(scalar_times) if len(cases)>=4 else None,
                           n=len(cases), wins=sum(v>1 for v in ranked), ratio=median(ranked),
                           ratio_p95=pct95(ranked) if len(cases)>=4 else None,
                           scalar_ms=median(c["time_ms"][c["best_scalar"]] for c in cases),
                           bit_ms=median(c["time_ms"]["bit_slices"] for c in cases))
    save(HERE/"results.json",dict(by_band=band_stats,rows=seq),verify)
    print(json.dumps(band_stats,ensure_ascii=True))


if __name__=="__main__":
    if "--memory" in sys.argv:
        print(json.dumps(worker(int(sys.argv[-2]),sys.argv[-1])))
    elif "--verify" in sys.argv:
        report(True)
        receipts=read(HERE/"raw.json.gz")["oracle"]
        for row in read(HERE/"roster.json.gz"):
            assert audit(row,METHODS["bit_slices"](*args(row)))==receipts[row["task"]]
    else:
        run()
        report(False)

