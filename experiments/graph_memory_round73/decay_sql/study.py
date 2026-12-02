"""Run or replay the preregistered four-plan hot, matched SQLite comparison."""
from collections import Counter, defaultdict
from contextlib import closing
import gzip
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
import tempfile
from time import perf_counter_ns
import sys

from physical import PLANS, create, execute, open_read, pack

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "decay_reads"))
from workload import every
from reader import oracle


def payload(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()


def save(name, value, verify):
    path = HERE / name
    data = payload(value)
    if verify:
        old = path.read_bytes()
        assert (gzip.decompress(old) if name.endswith(".gz") else old) == data, name
    else:
        path.write_bytes(gzip.compress(data,mtime=0) if name.endswith(".gz") else data)


def load():
    records = []
    for panel,entries in every():
        for key,(events, _, _, official) in entries:
            history = tuple(row for _,row in events)
            order = tuple(oracle(history))
            if official is not None:
                assert tuple(official) == order[:3]
            records.append((panel,key,history,order,official is not None))
    assert len(records) == 1811
    return records


def schedule(n):
    rng = random.Random(73091)
    jobs = [(i, k, m) for i in range(1, n+1) for k in (1,3) for m in range(len(PLANS))]
    for rep in range(6):
        rng.shuffle(jobs)
        yield from ((rep, *j) for j in jobs)


def q95(values):
    seq = sorted(values)
    i = (len(seq)-1)*.95
    base = int(i)
    return seq[base]+(i-base)*(seq[min(base+1,len(seq)-1)]-seq[base])


def collect(db,records):
    evidence = []
    for a,(panel,key,history,ref,official) in enumerate(records,1):
        enc = pack(history)
        row = dict(op=a, panel=panel, key=key, official=official, h=len(history),
                   snapshot_bytes=len(enc), header_bytes=2+2*len(history),
                   expected=list(ref[:3]), plans={})
        for k in (1,3):
            ks = {}
            for m in PLANS:
                counts = Counter()
                out,used,tie = execute(db,a,k,m,counts)
                assert out == ref[:k],(a,k,m,ref,out)
                assert 0<=used<=len(history)
                assert 0 < row["header_bytes"] <= counts["payload_bytes"] <= len(enc)
                counts.update(header_bytes=row["header_bytes"], data_bytes=counts["payload_bytes"]-row["header_bytes"],
                              early=int(used < len(history)), decoded_rows=used, tie=int(tie))
                ks[m] = dict(counts)
            row["plans"][str(k)] = ks
        evidence.append(row)
    return evidence


def summarize(evidence, raw):
    panel = {r["op"]:r["panel"] for r in evidence}
    times = defaultdict(list)
    for rep,a,k,m,elapsed in raw:
        times[(a,k,m)].append(elapsed/1000)
    assert len(times) == len(evidence)*8 and all(len(ns)==5 for ns in times.values())
    result={}
    for subset in ["all", *sorted(set(panel.values()))]:
        items = [r for r in evidence if subset == "all" or r["panel"]==subset]
        for k in (1,3):
            by_plan = {}
            for idx,m in enumerate(PLANS):
                work = Counter()
                for r in items:
                    work.update(r["plans"][str(k)][m])
                vals = [median(times[(r["op"],k,idx)]) for r in items]
                by_plan[m] = dict(n=len(items), totals=dict(work), p50_us=round(median(vals),3), p95_us=round(q95(vals),3))
            result[f"{subset}/{k}"] = by_plan
    return result


def main(check):
    records = load()
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".sqlite-") as directory:
        path = Path(directory)/"observations.sqlite"
        info = create(path, records)
        before = sha256(path.read_bytes()).hexdigest()
        with closing(open_read(path)) as db:
            evidence = collect(db, records)
            save("logical.json.gz",evidence,check)
            raw = []
            if check:
                raw = json.loads(gzip.decompress((HERE/"timings.json.gz").read_bytes()))
                expected = (list(j) for j in schedule(len(records)) if j[0])
                assert all(row[:4] == key and row[-1] > 0 for row,key in zip(raw,expected,strict=True))
            else:
                for rep,a,k,m in schedule(len(records)):
                    plan = PLANS[m]
                    start = perf_counter_ns()
                    out,used,tie = execute(db, a, k, plan)
                    delta = perf_counter_ns()-start
                    assert out == records[a-1][3][:k]
                    if rep:
                        raw.append([rep,a,k,m,delta])
                save("timings.json.gz",raw,False)
            assert sha256(path.read_bytes()).hexdigest() == before
    result = dict(archive=info, official_orders=sum(o for *_,o in records),
                  measured_calls=len(raw), plans=PLANS, cases=summarize(evidence,raw),
                  logical_sha256=sha256(payload(evidence)).hexdigest(),
                  timings_sha256=sha256(payload(raw)).hexdigest())
    # JSON comparison uses arrays for tuples.
    save("results.json",result,check)
    if not check:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu=winreg.QueryValueEx(key,"ProcessorNameString")[0].strip()
        save("environment.json",dict(cpu=cpu,sqlite=sqlite3.sqlite_version,python=platform.python_version(),
                                    OS=platform.platform(),seed=73091,sqlite_cache_kib=4096,
                                    timer="perf_counter_ns", measured_rounds=5,unmeasured_rounds=1),False)
    print(info,result["official_orders"],result["measured_calls"])
    for k in (1,3):
        for m,v in result["cases"][f"all/{k}"].items():
            print(k,m,v["p50_us"],v["p95_us"],v["totals"])


if __name__ == "__main__":
    main("--verify" in sys.argv)

