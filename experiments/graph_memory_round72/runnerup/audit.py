"""Independently replay exact rank supports, shortest witnesses and an early-stopping direct baseline."""
from collections import Counter
from fractions import Fraction
import gzip
from itertools import combinations
import json
from math import lcm
from pathlib import Path
from random import Random
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"slots"))
# Only reuse the frozen window source. Build masks, scores, tie breaks and ranks independently.
from evaluate import windows


def projector(events):
    unit=lcm(*(den for den,_ in events))
    weights=[int(unit*Fraction(1,den)) for den,_ in events]
    assert all(den>0 and len(set(files))==len(files) for den,files in events)
    def rank(mask):
        votes={}
        latest={}
        for j,(_,ids) in enumerate(events):
            if (1<<j)&mask:
                for pos,f in enumerate(ids):
                    votes[f]=votes.get(f,0)+weights[j]
                    latest[f]=(j,-pos)
        return sorted(votes,key=lambda f:(votes[f],latest[f]),reverse=True)
    return rank


def masks(groups,fixed):
    for size in range(len(groups)+1):
        for chosen in combinations(groups,size):
            yield size,fixed|sum(chosen)


def compare_window(events,required,groups,rows,out):
    all_bits=(1<<len(events))-1
    assert (required|sum(groups))==all_bits and sum(groups)+required==all_bits
    mandatory={p for i,(_,files) in enumerate(events) if (1<<i)&required for p in files}
    movable={p for i,(_,files) in enumerate(events) if not (1<<i)&required for p in files}
    targets=mandatory-movable
    assert {r[0] for r in rows}==targets
    survivors={row[0]:set() for row in rows}
    shortest={}
    archived={row[3] for row in rows if row[3] is not None}
    requested={}
    rank=projector(events)
    worlds=list(masks(groups,required))
    for size,mask in worlds:
        order=rank(mask)
        if mask in archived or mask in (required,all_bits):
            requested[mask]=order
        for pos,p in enumerate(order,1):
            if p in survivors:
                survivors[p].add(pos)
                if pos==2:
                    shortest.setdefault(p,size)
    assert len({mask for _,mask in worlds})==len(worlds)
    out["all_worlds"]+=len(worlds)
    out["all_windows"]+=1
    for p,base,positions,mask,_ in rows:
        assert requested[required][base-1]==p and sorted(survivors[p])==positions
        assert (mask is not None)==(p in shortest)
        if mask is not None:
            assert requested[mask][1]==p
            size=sum(bool(mask&g) for g in groups)
            excess=size-shortest[p]
            out["feasible"]+=1
            out["shortest_size_"+str(shortest[p])]+=1
            out["returned_not_shortest"]+=excess>0
            out["max_excess"]=max(out["max_excess"],excess)
        out["all_targets"]+=1
    base_leaders=[p for p,base,*_ in rows if base==1]
    assert len(base_leaders)<=1
    if not base_leaders:
        return
    p=base_leaders[0]
    # Same mandatory-only endpoint is available to both methods. Evaluate the full endpoint only if different.
    out["windows_with_eligible_leader"]+=1
    out["distinct_full_endpoint_evaluations"]+=all_bits!=required
    high=requested[all_bits].index(p)+1
    if high<2:
        assert p not in shortest
        return
    out["nontrivial_windows"]+=1
    out["worlds_across_nontrivial_windows"]+=len(worlds)
    if high==2:
        out["full_is_witness"]+=1
        assert p in shortest
        return
    found=False
    for _,mask in worlds:
        if mask in (required,all_bits):
            continue
        out["early_stop_extra_order_evaluations"]+=1
        if rank(mask).index(p)==1:
            found=True
            break
    assert found==(p in shortest)


def synthetic_check():
    rng=Random(72025)
    stats=Counter()
    for _ in range(500):
        width=rng.randint(1,7)
        n=rng.randint(0,10)
        other=list(range(1,width+rng.randint(2,10)))
        rows=[rng.sample(other,width) for _ in range(n)]
        fixed=[0,*rng.sample(other,width-1)]
        rng.shuffle(fixed)
        j=rng.randrange(n+1)
        rows.insert(j,fixed)
        rank=projector([(len(r),r) for r in rows])
        groups=[1<<i for i in range(len(rows)) if i!=j]
        feasible={size for size,mask in masks(groups,1<<j) if rank(mask)[1:2]==[0]}
        assert not feasible or min(feasible)<=2
        stats[str(min(feasible,default=-1))]+=1
    return dict(stats)


def main(verify):
    archived=json.loads(gzip.decompress((HERE/"per-target.json.gz").read_bytes()))
    receipt={(r,s,t,k):rows for r,s,t,k,rows in archived}
    assert len(archived)==len(receipt)
    counts={}
    for w in windows():
        events,blocks=w["events"],w["blocks"]
        mandatory=blocks[-1]
        run=w["run"]
        for mode in (["independent"] if run=="2" else ["independent","grouped"]):
            groups=blocks[:-1] if mode=="grouped" else [1<<j for j in range(len(events)) if not ((1<<j)&mandatory)]
            out=counts.setdefault(run+"/"+mode,Counter())
            rows=receipt.pop((run,w["session"],w["stop"],mode))
            compare_window(events,mandatory,groups,rows,out)
    assert not receipt
    source=json.loads((HERE/"results.json").read_bytes())
    for name,p in counts.items():
        s=source["panels"][name]["counts"]
        assert (p["feasible"],p["all_targets"],p["all_worlds"],p["nontrivial_windows"]) == (
            s["second"],s["eligible_targets"],s["oracle_worlds"],s["nontrivial"])
    synth=synthetic_check()
    assert synth==source["synthetic"]["minimal_size"]
    result=(json.dumps(dict(panels=counts,synthetic_shortest=synth),indent=2,sort_keys=True)+"\n").encode()
    file=HERE/"audit.json"
    if verify:
        assert file.read_bytes()==result
    else:
        file.write_bytes(result)
    print(json.dumps(counts))


if __name__=="__main__":
    main("--verify" in sys.argv)
