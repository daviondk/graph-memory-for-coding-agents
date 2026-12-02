"""Six-way paired SQLite comparison of two exact serving algorithms and a fixed dispatch rule."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import platform
import random
import sqlite3
import tempfile
from time import perf_counter_ns

from operators import HERE,PROJECTED,BELOW,regressions,solve
from base import DATASETS,hashfile,oracle,read,save,windows
from compact_control import Compact,build
from run import quantile

METHODS=tuple((s,a) for s in ("raw","tagged") for a in ("exhaustive","canonical","dispatch"))
WILLIAMS=(0,1,5,2,4,3)


def qualified(s,a):
    return s+"_"+a


def independent(events):
    n=len(events)
    catalog=sorted({p for _,_,row in events for _,p in row})
    orders=[oracle(events,s,len(catalog)) for s in range(1<<n)]
    answer=[]
    for m in range(1<<n):
        placements={p:[] for p in catalog}
        worlds=0
        for s,order in enumerate(orders):
            if s&m!=m:continue
            worlds+=1
            for i,p in enumerate(order,1):
                placements[p].append(min(i,BELOW))
        answer.append(tuple((p,min(v),max(v),len(v)<worlds) for p,v in sorted(placements.items())))
    return answer


def detail_panel(name,folder,verify_only):
    bank=read(DATASETS[name])
    cases=windows(bank)
    schedule=read(PROJECTED/"times.json.gz")[name]["classify"]["order"]
    views={}
    sizes={}
    try:
        for st in ("raw","tagged"):
            path=folder/(st+".db")
            sizes[st]=build(path,bank,cases,st=="tagged")
            views[st]=Compact(path,st)
        expected={}
        dig=hashlib.sha256()
        coverage=Counter()
        loads={m:{} for m in ("raw","tagged")}
        for w,_,_,events in cases:
            answer=independent(events)
            for m,result in enumerate(answer):
                expected[w,m]=result
                dig.update((json.dumps(result,separators=(",",":"))+"\n").encode())
                coverage["windows_with_pins"]+=1
                coverage["file_endpoints"]+=len(result)
                for p,lo,hi,absent in result:
                    coverage["can_be_absent"]+=absent
                    coverage["both_below"]+=lo==BELOW
                    coverage["worst_only_below"]+=int(lo<BELOW and hi==BELOW)
                for st,view in views.items():
                    full,hot=view.get(w)
                    stats={}
                    for alg in ("exhaustive","canonical","dispatch"):
                        calculated,count=solve(full,hot,m,alg)
                        assert calculated==result,(name,w,m,st,alg)
                        stats[alg]=count
                    loads[st][w,m]=(len(full)-m.bit_count(),stats)
        assert len(schedule)==min(256,len(expected)) and len({tuple(x) for x in schedule})==len(schedule)
        loads_by_storage={}
        for st in ("raw","tagged"):
            blocks={}
            for w,m in schedule:
                free,stats=loads[st][w,m]
                group=blocks.setdefault(free,Counter())
                group["requests"]+=1
                group.update(stats)
            loads_by_storage[st]={str(i):dict(z) for i,z in sorted(blocks.items())}
        signature=dict(windows=len(cases),schedule=len(schedule),bank_sha256=hashfile(DATASETS[name]),answer_sha256=dig.hexdigest(),
                       source_counts=dict(coverage),rankings_in_schedule=loads_by_storage)
        if verify_only:return signature,None,None
        raw={qualified(*m):[] for m in METHODS}
        for rotation in range(6):
            order=[METHODS[(i+rotation)%6] for i in WILLIAMS]
            for st,alg in order:
                fn=views[st].get
                run=[]
                for w,m in schedule:
                    start=perf_counter_ns()
                    full,hot=fn(w)
                    result,count=solve(full,hot,m,alg)
                    run.append(perf_counter_ns()-start)
                    assert result==expected[w,m]
                raw[qualified(st,alg)].append(run)
        stats={}
        for method,runs in raw.items():
            samples=sum(runs,[])
            stats[method]=dict(p50_us=quantile(samples,.5),p95_us=quantile(samples,.95),
                               rounds_p50_us=[quantile(r,.5) for r in runs],rounds_p95_us=[quantile(r,.95) for r in runs],
                               count=len(samples))
        return signature,dict(storage=sizes,queries=stats),dict(order=schedule,ns=raw)
    finally:
        for v in views.values():v.db.close()


def synthetic():
    # A single immutable history, with nested masks for each of two placements at a given density.
    rng=random.Random(700419)
    es=[]
    for j in range(16):
        ps=rng.sample(range(1,49),12)
        es.append((j,len(ps),list(enumerate(ps))))
    scattered=list(range(16))
    random.Random(700420).shuffle(scattered)
    schedules={"prefix":list(range(16)),"scattered":scattered}
    records=[]
    memo={}
    for pattern,free_order in schedules.items():
        for free in range(17):
            mask=((1<<16)-1)^sum(1<<i for i in free_order[:free])
            # Both algorithms receive the same complete, already-read source rows. No SQLite here.
            if mask in memo:
                entry=dict(memo[mask],reused_identical_mask=True)
            else:
                answers={}
                costs={}
                # Two rounds in reverse relative order, preventing one method always taking the cold pass.
                for rep,methods in enumerate((("exhaustive","canonical"),("canonical","exhaustive"))):
                    for mode in methods:
                        start=perf_counter_ns()
                        result,num=solve(es,es,mask,mode)
                        duration=perf_counter_ns()-start
                        if mode in answers:assert answers[mode]==result
                        answers[mode]=result
                        v=costs.setdefault(mode,dict(rankings=num,ns=[]))
                        assert v["rankings"]==num
                        v["ns"].append(duration)
                assert answers["exhaustive"]==answers["canonical"]
                entry=dict(algorithms=costs,answer_sha256=hashlib.sha256(json.dumps(answers["canonical"]).encode()).hexdigest(),
                           reused_identical_mask=False)
                memo[mask]=entry
            records.append(dict(pattern=pattern,free=free,mask=mask,**entry))
    return dict(seed=700419,mask_seed=700420,events=es,rows=records)


def synthetic_signature(result):
    return [(v["pattern"],v["free"],v["mask"],v["answer_sha256"],v["algorithms"]["canonical"]["rankings"],
             v["algorithms"]["exhaustive"]["rankings"]) for v in result["rows"]]


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check",action="store_true",help="Recompute all deterministic answers and retain published timings")
    opts=cli.parse_args()
    regressions()
    sig,performance,raw={},{},{}
    for panel in DATASETS:
        with tempfile.TemporaryDirectory(prefix="dispatch-sqlite-",dir=HERE) as folder:
            sig[panel],performance[panel],raw[panel]=detail_panel(panel,Path(folder),opts.check)
        print(panel,sig[panel]["source_counts"],flush=True)
    syn=synthetic()
    if opts.check:
        assert sig==read(HERE/"verified.json")
        assert synthetic_signature(syn)==synthetic_signature(read(HERE/"synthetic.json"))
    else:
        save(HERE/"verified.json",sig)
        save(HERE/"timing.json",dict(environment=dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version,os=platform.platform(),
             clock="perf_counter_ns",warm_rounds=6,base_order=WILLIAMS),panels=performance))
        save(HERE/"times.json.gz",raw)
        save(HERE/"synthetic.json",syn)
    print("All endpoint triples verified.")
