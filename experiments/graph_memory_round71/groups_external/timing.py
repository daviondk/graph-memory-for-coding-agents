"""Frozen file to both endpoint witnesses in memory. Median of four paired repeats per window."""
import argparse
import os
import platform
import statistics
import time
from core import HERE,SOURCES,enumerate_groups,extrema,ranks,read,save,signature,windows


def compute(name,w):
    if name=="enumeration":
        return enumerate_groups(w["events"],w["blocks"])[0]
    return extrema(w["events"],w["blocks"],1<<(len(w["blocks"])-1))[0]


def validate(w,answers):
    left=answers["enumeration"];right=answers["witnesses"]
    assert {p:r[:3] for p,r in left.items()}=={p:r[:3] for p,r in right.items()}
    for solution in (left,right):
        orders={}
        for p,(lo,hi,_,m1,m2) in solution.items():
            for m,rank in ((m1,lo),(m2,hi)):
                if m not in orders:
                    orders[m]={q:i for i,q in enumerate(ranks(w["events"],m),1)}
                assert orders[m][p]==rank
                assert m&w["blocks"][-1]==w["blocks"][-1] and all((m&g) in (0,g) for g in w["blocks"])


def measure():
    records={}
    for run in SOURCES:
        selected=sorted(windows(run),key=signature)[:64]
        assert len(selected)==64
        rows=[]
        for i,w in enumerate(selected):
            warm={mode:compute(mode,w) for mode in ("enumeration","witnesses")}
            validate(w,warm)
            samples={"enumeration":[],"witnesses":[]}
            for repeat in range(4):
                order=list(samples) if (repeat+i)%2==0 else list(reversed(samples))
                answers={}
                for name in order:
                    t=time.perf_counter_ns()
                    val=compute(name,w)
                    elapsed=time.perf_counter_ns()-t
                    answers[name]=val
                    samples[name].append(elapsed)
                assert answers==warm
            rows.append(dict(session=w["session"],stop=w["stop"],sha=signature(w),ns=samples))
        records[run]=rows
    return records


def percentile(values,q):
    s=sorted(values); v=(len(s)-1)*q
    a=int(v);b=min(len(s)-1,a+1)
    return (s[a]+(s[b]-s[a])*(v-a))/1000


def analyze(raw):
    result={}
    for run,rows in raw.items():
        assert [(w["session"],w["stop"],signature(w)) for w in sorted(windows(run),key=signature)[:64]]==[
          (r["session"],r["stop"],r["sha"]) for r in rows]
        m={k:[statistics.median(r["ns"][k]) for r in rows] for k in ("witnesses","enumeration")}
        result[run]={k:dict(p50_us=percentile(x,.5),p95_us=percentile(x,.95)) for k,x in m.items()}
        result[run]["paired_witness_minus_brute_p50_us"]=statistics.median(a-b for a,b in zip(m["witnesses"],m["enumeration"]))/1000
        result[run]["witness_faster_windows"]=sum(a<b for a,b in zip(m["witnesses"],m["enumeration"]))
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--verify",action="store_true");opt=cli.parse_args()
    if opt.verify:
        raw=read(HERE/"times.json.gz")
    else:
        assert not (HERE/"times.json.gz").exists(),"Raw measurements already exist."
        raw=measure();save("times.json.gz",raw)
    summary=analyze(raw)
    if not opt.verify:
        save("machine.json",dict(python=platform.python_version(),platform=platform.platform(),cpu=platform.processor(),
             logical_cpus=os.cpu_count(),timer="perf_counter_ns",resolution=time.get_clock_info("perf_counter").resolution))
    save("timing.json",summary,opt.verify)
    print(summary)
