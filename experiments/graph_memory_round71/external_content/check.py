"""Exact enumeration on short windows; separately log long-window adverse and singleton checks."""
from collections import Counter
import sys
from project2 import HERE,load,store
from audit import ranks


def inspect(window,expected):
    n=len(window)
    base=ranks(window,set())
    front=list(base)[:3]
    assert front==expected["front"]
    required=range(n-1)
    all_checked=n<=8
    c=Counter(windows=1, exhaustive_windows=int(all_checked), long_windows=int(not all_checked))
    masks=range(1<<(n-1)) if all_checked else [0]+[1<<i for i in required]
    safe1=set(front)
    maximum=dict((p,base[p]) for p in front)
    permutations=exits=0
    ref={}
    for mask in masks:
        z={i for i in required if mask>>i&1}
        order=ranks(window,z)
        c["mask_evaluations"]+=1
        candidates=list(order)[:3]
        for p in front:
            if maximum[p] is not None:
                maximum[p]=max(maximum[p],order[p]) if p in order else None
            if n<=8 and len(z)>=2 and p not in candidates:
                ref[p]=min(ref.get(p,n),len(z))
        if len(z)==1:
            safe1.intersection_update(candidates)
            permutations+=candidates!=front
            exits+=set(candidates)!=set(front)
    if not all_checked:
        for p in front:
            adverse={i for i in required if p in window[i][2]}
            worst=ranks(window,adverse).get(p)
            c["canonical_rank_evaluations"]+=1
            assert maximum[p] is None or worst is None or worst>=maximum[p]
            maximum[p]=worst
    assert set(expected["safe1"])==safe1
    assert set(expected["safeall"])=={p for p,v in maximum.items() if v is not None and v<=3}
    assert all(maximum[p]==expected["any_worst"][str(p)] for p in front)
    assert (permutations,exits)==(expected["one_order_changes"],expected["one_set_changes"])
    return c


def main(verify):
    bank,rows=load(HERE/"events.json.gz"),load(HERE/"rows.json.gz")
    result={}
    for name,panel in rows.items():
        mode,h=name.split("/H")
        horizon=int(h)
        c=Counter()
        for s,forecasts in panel.items():
            seq=bank[s][mode]
            for i,expected in enumerate(forecasts):
                c.update(inspect(seq[max(0,i-horizon+1):i+1],expected))
        result[name]=dict(c)
    store("audit.json",result,verify)
    print(result)


if __name__=="__main__":
    main("--verify" in sys.argv)
