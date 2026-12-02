"""Independent oracle, verification of all returned masks and small adversarial/equal-score examples."""
from collections import Counter,defaultdict
from fractions import Fraction
from hashlib import sha256
from math import lcm
from pathlib import Path
import random
from statistics import median
import subprocess
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from io72 import read,save
from methods import METHODS,common


def oracle_rank(events,mask,who,rational=True):
    # Different representation: chronological iteration, separately updated last occurrence.
    u=lcm(*(d for d,_ in events))
    votes=defaultdict(int)
    tie={}
    for i,(d,rs) in enumerate(events):
        if not (mask>>i)&1:
            continue
        weight=Fraction(1,d) if rational else u//d
        for pos,p in enumerate(rs):
            votes[p]+=weight
            tie[p]=(-i,pos)
    order=sorted(votes,key=lambda p:(-votes[p],tie[p]))
    return order.index(who)+1


def all_masks(events,fixed):
    masks=[fixed]
    for i in range(len(events)):
        if not fixed>>i&1:
            masks += [v|(1<<i) for v in masks]
    return masks


def synthetic():
    # Opponent tied but in later row, tied in earlier row, joint tie on mandatory row,
    # no competitor, interleaved pinned and optional rows, multiple obligatory appearances.
    cases=[([(1,["p"]),(1,["q"])],1,"p"),
           ([(1,["q"]),(1,["p"])],2,"p"),
           ([(2,["p","q"]),(2,["q","r"])],1,"p"),
           ([(1,["p"])],1,"p"),
           ([(2,["q","r"]),(2,["p","s"]),(2,["t","q"])],2,"p"),
           ([(2,["p","q"]),(1,["t"]),(2,["p","r"])],5,"p")]
    widths=[11,13,17,19,23,29,31,37]
    rs=[(width,[f"{j}:{p}" for p in range(width)]) for j,width in enumerate(widths)]
    # Keep one shared strong rival and many equal-score blockers to exercise the Int encoding.
    for j in range(len(rs)-1):
        rs[j][1][0]="q"
    rs[-1][1][0]="p"
    cases.append((rs,1<<(len(rs)-1),"p"))
    rng=random.Random(72083)
    for _ in range(120):
        n=rng.randrange(2,7)
        fixed=rng.randrange(1,1<<n)
        events=[]
        for i in range(n):
            rs=rng.sample(list("abcdef"),rng.randrange(1,5))
            if fixed>>i&1:
                rs.insert(rng.randrange(len(rs)+1),"p")
            events.append((len(rs),rs))
        cases.append((events,fixed,"p"))
    counted=Counter()
    for events,fixed,p in cases:
        q=common(events,fixed,p)
        truth=any(oracle_rank(events,m,p)==2 for m in all_masks(events,fixed))
        for name,(build,run) in METHODS.items():
            state=build(q)
            details={}
            witness=run(q,state,details)
            assert "unknown" not in details and (witness is not None)==truth
            if witness is not None:
                assert witness&fixed==fixed and oracle_rank(events,witness,p)==2
            counted["int_fallback"]+=details.get("int_fallback",False)
        counted["sat" if truth else "unsat"]+=1
    assert counted["int_fallback"]>0
    return counted


def main():
    syn=synthetic()
    roster={r["key"]:r for r in read(HERE/"roster.json.gz")}
    proof=read(HERE/"results.json")
    timings=read(HERE/"raw-times.json.gz")
    positive=negative=exhausted=0
    outcomes=Counter()
    audited=Counter()
    masks_seen=set()
    for key,r in roster.items():
        tx=proof["outcomes"][key]
        truth=tx["sat"]
        events=r["events"]
        assert oracle_rank(events,r["fixed"],r["p"])==1
        assert tx["endpoint"]==(oracle_rank(events,(1<<len(events))-1,r["p"])<=2)
        if not truth:
            negative+=1
            for mask in all_masks(events,r["fixed"]):
                assert oracle_rank(events,mask,r["p"],False)!=2
                exhausted+=1
        else:
            positive+=1
        outcomes[r["cell"]+"/"+("SAT" if truth else "UNSAT")]+=1
    for v in timings:
        r=roster[v["key"]]
        actual=proof["outcomes"][v["key"]]["sat"]
        if v["sat"] is None:
            audited["unknown"]+=1
            continue
        assert v["sat"]==actual
        if actual:
            m=v["witness"]
            assert 0<=m<1<<len(r["events"]) and m&r["fixed"]==r["fixed"]
            # Every returned occurrence checked, including repeated physical repetitions.
            assert oracle_rank(r["events"],m,r["p"])==2
            masks_seen.add((r["key"],m))
            audited["verified_witness_returns"]+=1
        else:
            assert v["witness"] is None
            audited["verified_unsat_returns"]+=1
    first=[r for r in timings if r["repeat"]==0]
    counters={}
    for name in METHODS:
        for mode in ("bound","direct"):
            subset=[r for r in first if r["method"]==name and r["mode"]==mode and not r["endpoint"]]
            stats=Counter()
            for row in subset:
                s=row["stats"]
                stats["solver_called"]+=1
                for field in ("masks","nodes","coalitions","int_fallback"):
                    if field in s:
                        stats[field]+=s[field]
                if name=="z3":
                    z=s["z3_counters"]
                    stats["provided_a_conflict_counter"]+=any("conflict" in f for f in z)
                    for f,val in z.items():
                        stats[f]+=val
            counters[mode+"/"+name]=stats
    clocks=[]
    code="import sys,time;sys.path.insert(0,'.local');t=time.perf_counter_ns();import z3;print(time.perf_counter_ns()-t)"
    for _ in range(5):
        clocks.append(int(subprocess.check_output([sys.executable,"-B","-c",code],cwd=HERE)))
    info=dict(synthetic=syn,true_queries=positive,false_queries=negative,negative_masks_exhausted=exhausted,
              per_cell=outcomes,physical_checks=audited,distinct_witnesses=len(masks_seen),
              solver_work_first_repeat=counters,external_import_ns=clocks,external_import_median_ms=median(clocks)/1e6,
              sha256={k:sha256((HERE/k).read_bytes()).hexdigest() for k in ("results.json","raw-times.json.gz","roster.json.gz")})
    verify="--verify" in sys.argv
    path=HERE/"verification.json"
    if verify:
        old=read(path)
        # Import timing depends on the system. Every scientific result is deterministic.
        assert all(info[k]==v for k,v in old.items() if not k.startswith("external_import_"))
        assert all(n>0 for n in clocks)
    else:
        save(path,info)
    print(info)


if __name__=="__main__":
    main()
