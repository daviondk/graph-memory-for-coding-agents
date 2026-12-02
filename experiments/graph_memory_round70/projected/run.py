"""Fully check every natural mask, then benchmark equivalent warm SQLite point and pinned queries."""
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

from archive_plan import Archive,setup
from base import DATASETS,HERE,examples,filtered,hashfile,inventory,oracle,read,save,windows
from sqlite_plans import MODES,View,build

ALL=(*MODES,"archive_lookup")


def oracle_class(events,reference,m):
    paths=sorted({p for _,_,row in events for _,p in row})
    orders=[(s,top) for s,top in enumerate(reference) if s&m==m]
    out=[]
    for p in paths:
        found=[top.index(p)+1 for _,top in orders if p in top]
        # Absence is an event-membership property. A=M itself witnesses absence iff none
        # of its mandatory rows contain the file.
        missing=all(not(m>>j&1) or all(q!=p for _,q in row) for j,(_,d,row) in enumerate(events))
        flags=sum(1<<(i-1) for i in set(found))
        out.append((p,2 if len(found)==len(orders) else int(bool(found)),missing,flags))
    return tuple(out)


def serial(h,answer):
    h.update(json.dumps(answer,separators=(",",":")).encode())
    h.update(b"\n")


def validate(views,cases):
    stats=Counter()
    digests={k:hashlib.sha256() for k in ("top","classify")}
    tasks=[]
    witnesses=[]
    for wid,sid,lo,events in cases:
        cut=filtered(events)
        members=inventory(events)
        reduced=inventory(cut)
        n=len(events)
        ref=[oracle(events,s) for s in range(1<<n)]
        union={p for order in ref for p in order}
        assert set(reduced)==union==set(views["archive_lookup"].candidates(views["normalized_archive"].meta(wid)))
        assert all(members[p]==reduced[p] for p in union)
        assert all(oracle(cut,s)==order for s,order in enumerate(ref))
        for mask,original in enumerate(ref):
            tasks.append((wid,mask))
            expected_class=oracle_class(events,ref,mask)
            for view in views.values():
                assert view.top(wid,mask)==original,(sid,wid,mask,type(view))
                assert view.classify(wid,mask)==expected_class,(sid,wid,mask,type(view))
            serial(digests["top"],original)
            serial(digests["classify"],expected_class)
            stats["masks"]+=1
            stats["mask_pairs"]+=1<<(n-mask.bit_count())
            stats["file_status_queries"]+=len(members)
            for p,k,missing,places in expected_class:
                stats[("unreachable","conditional","guaranteed")[k]]+=1
                stats["unreachable_but_mandatory_present"]+=int(not missing and not k)
        stats["windows"]+=1
        stats["all_memberships"]+=sum(len(v) for _,_,v in events)
        stats["projected_memberships"]+=sum(len(v) for _,_,v in cut)
        stats["windows_without_removal"]+=int(len(reduced)==len(members))
        stats["preserved_candidates"]+=len(reduced)
        stats["original_candidates"]+=len(members)
        witnesses.append((wid,sid,lo,n,len(members),sorted(union)))
    return dict(counts=dict(stats),sha256={k:h.hexdigest() for k,h in digests.items()}),tasks,witnesses


def quantile(ts,p):
    x=sorted(ts)
    ix=(len(x)-1)*p
    i=int(ix)
    return (x[i]+(ix-i)*(x[min(i+1,len(x)-1)]-x[i]))/1000


def run_panel(name,bank,directory,check):
    cases=windows(bank)
    build_stats={}
    for mode in MODES:
        build_stats[mode]=build(directory/(mode+".db"),mode,bank,cases)
    build_stats["archive_lookup"]=setup(directory/"archive_lookup.db",bank)
    views={m:View(directory/(m+".db"),m) for m in MODES}
    views["projected_windows"].cold=views["packed_archive"]
    views["mask_table"].cold=views["packed_archive"]
    views["archive_lookup"]=Archive(directory/"archive_lookup.db",views["normalized_archive"])
    try:
        verify,tasks,ledger=validate(views,cases)
        verify.update(episodes=len(bank),nonempty_episodes=sum(bool(v) for v in bank.values()),
                      max_window=max(len(s) for _,_,_,s in cases),bank_sha256=hashfile(DATASETS[name]))
        if check:
            return verify,ledger,None,None
        raw={}
        for query,limit in (("top",512),("classify",256)):
            order=tasks.copy()
            random.Random(707031).shuffle(order)
            order=order[:limit]
            rnd={mode:[] for mode in ALL}
            for rotation in range(6):
                method_order=ALL[rotation:]+ALL[:rotation]
                for mode in method_order:
                    run=[]
                    fn=getattr(views[mode],query)
                    for w,m in order:
                        t=perf_counter_ns()
                        result=fn(w,m)
                        run.append(perf_counter_ns()-t)
                    rnd[mode].append(run)
            raw[query]={"order":order,"ns_by_round":rnd}
        timing={}
        for query,obs in raw.items():
            timing[query]={}
            for m,rs in obs["ns_by_round"].items():
                ts=[n for run in rs for n in run]
                timing[query][m]={"calls":len(ts),"p50_us":quantile(ts,.5),"p95_us":quantile(ts,.95),
                                  "round_p95_us":[quantile(r,.95) for r in rs]}
        for mode,stat in build_stats.items():
            extra=build_stats["packed_archive"]["bytes"] if mode in ("mask_table","projected_windows") else (
                build_stats["normalized_archive"]["bytes"] if mode=="archive_lookup" else 0)
            stat["required_complete_source_bytes"]=extra
            stat["end_to_end_bytes"]=stat["bytes"]+extra
        return verify,ledger,dict(build=build_stats,warm=timing),raw
    finally:
        for v in views.values():v.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check",action="store_true",help="Rebuild the databases and verify every mask and pin set without replacing timings")
    cli.add_argument("--scratch",type=Path,default=HERE)
    opts=cli.parse_args()
    checks,ledger,metrics,times={},{},{},{}
    for panel,p in DATASETS.items():
        with tempfile.TemporaryDirectory(prefix="sqlite-scratch-",dir=opts.scratch) as root:
            checks[panel],ledger[panel],metrics[panel],times[panel]=run_panel(panel,read(p),Path(root),opts.check)
        print(panel,checks[panel]["counts"],flush=True)
    for name,value in (("logical.json",checks),("windows.json.gz",ledger),("examples.json",examples())):
        dest=HERE/name
        if opts.check:
            assert read(dest)==json.loads(json.dumps(value)),name
        else:
            save(dest,value)
    if not opts.check:
        save(HERE/"measurements.json",dict(environment=dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version,
             os=platform.platform(),page_bytes=4096,clock="perf_counter_ns",warm_rounds=6),panels=metrics))
        save(HERE/"times.json.gz",times)
