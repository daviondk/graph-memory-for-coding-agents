"""Verify every historic, channel-conditional answer and measure the stored SQLite projection."""
import argparse
from itertools import product
from pathlib import Path
from statistics import median
import tempfile
from time import perf_counter_ns
import sys
from reduce import answers, edge_count, offline, online, optimal_sequence, valid

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"timeline"))
from bench import observations, store, load
from journal import build, restore

MODES=("full","cap","joint_only","local","reuse","optimal")


def size(groups):
    writes=entries=0
    for series in groups:
        last=None
        for row in series:
            value=row[1:]
            if value!=last:
                writes+=1
                entries+=edge_count(value)
            last=value
    return writes,entries


def brute_dp():
    plain=(1,3,1,(),())
    search=(1,3,1,(3,),())
    imports=(1,3,1,(),(3,))
    opts=[(plain,),(search,),(imports,),(plain,search),(search,imports),(plain,search,imports)]
    checked=0
    for length in (1,2,3,4):
        for series in product(opts,repeat=length):
            selected,cost=optimal_sequence(series)
            def objective(path):
                old=None
                n=m=0
                for state in path:
                    if state!=old:
                        n+=1
                        m+=edge_count(state)
                    old=state
                return n,m
            assert cost==min(map(objective,product(*series)))==objective(selected)
            checked+=1
    return checked


def compute(groups,depths,mode):
    if mode!="optimal":
        return [list(online(rows,depths,mode)) for rows in groups]
    projected=[]
    for rows in groups:
        selected,cost=offline(rows,depths)
        assert size([selected])==cost
        projected.append(selected)
    return projected


def verify_contract(groups,projected,depths,mode):
    differing=errors=checked=0
    bymask=[0]*4
    first=None
    for traj,(old,new) in enumerate(zip(groups,projected,strict=True)):
        for r,v in zip(old,new,strict=True):
            assert r[:4]==v[:4]
            n,h,s,a=r[2:]
            p,q=v[4:]
            original=answers(n,h,s,a,depths,(0,1,2,3))
            rewritten=answers(n,h,p,q,depths,(0,1,2,3))
            diff=[i for i in range(len(original)) if original[i]!=rewritten[i]]
            if diff and first is None:
                first=dict(trajectory_index=traj,step=r[0],source=r[1],pool=n,keep=h,
                           search=s,imports=a,retained=[p,q],depth=depths[diff[0]//4],
                           mask=diff[0]%4,expected=original[diff[0]],reconstructed=rewritten[diff[0]])
            for i in diff:
                bymask[i%4]+=1
            differing+=bool(diff)
            errors+=len(diff)
            checked+=len(original)
    if mode in ("full","cap","local","reuse","optimal"):
        assert not errors,mode
    return dict(inexact_steps=differing,inexact_ordered_lists=errors,checked=checked,
                errors_by_mask=bymask,first_example=first)


def audit(verify):
    claims={}
    clocks={} if not verify else load(HERE/"timings.json.gz")
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".work-") as directory:
        folder=Path(directory)
        for tag in ("R67","R65"):
            for fresh in (True,False):
                groups,_=observations(tag,fresh)
                keys=[(i,r[0]) for i,rs in enumerate(groups) for r in rs]
                for depths in ((3,),(1,3,5)):
                    label=f"{tag}-"+("fresh" if fresh else "stale")+"-"+"_".join(map(str,depths))
                    panel={}
                    for mode in MODES:
                        repeats=1 if verify else 5
                        times=[]
                        for _ in range(repeats):
                            valid.cache_clear()
                            start=perf_counter_ns()
                            projected=compute(groups,depths,mode)
                            times.append((perf_counter_ns()-start)/1e6)
                        if not verify:
                            clocks[label+"/"+mode]=times
                        ws,es=size(projected)
                        file=folder/f"{label}-{mode}.db"
                        db,_=build(file,projected,"whole")
                        stored=restore(db,"whole",keys)
                        assert stored==[v[1:] for rows in projected for v in rows]
                        assert ws==db.execute("SELECT COUNT(*) FROM v").fetchone()[0]
                        assert es*4==db.execute("SELECT SUM(length(search)+length(imports)) FROM v").fetchone()[0]
                        db.close()
                        results=verify_contract(groups,projected,depths,mode)
                        per_traj=[dict(states=len(rows),writes=size([rows])[0],entries=size([rows])[1])
                                  for rows in projected]
                        panel[mode]=dict(**results,states=len(keys),rows=ws,entries=es,database_bytes=file.stat().st_size,
                                         encode_ms=median(clocks[label+"/"+mode]),by_trajectory=per_traj)
                    assert (panel["optimal"]["rows"],panel["optimal"]["entries"])<=(
                            panel["reuse"]["rows"],panel["reuse"]["entries"])
                    claims[label]=panel
    checks=brute_dp()
    if verify:
        import json
        assert json.loads(json.dumps(claims))==load(HERE/"results.json.gz")
        assert load(HERE/"audit.json")==dict(short_sequences=checks)
    else:
        store(HERE/"results.json.gz",claims)
        store(HERE/"audit.json",dict(short_sequences=checks))
        store(HERE/"timings.json.gz",clocks)
    print("Counterfactual top-k verified for all policies; joint-only failures recorded.",checks)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    audit(cli.parse_args().verify)
