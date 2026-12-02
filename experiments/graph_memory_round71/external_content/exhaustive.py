"""Supplement after seeing stream lengths: enumerate every H16 mask and recover exact withdrawal distances."""
from collections import Counter
from math import lcm
import sys

from project2 import HERE,load,store


def verify_window(window,expected):
    n=len(window)
    all_on=(1<<n)-1
    scale=lcm(*(d for _,d,_ in window))
    sources=[(1<<j,scale//d,ids) for j,(_,d,ids) in enumerate(window)][::-1]
    original=expected["front"]
    distance={p:None for p in original}
    worst={p:0 for p in original}
    for removed in range(1<<(n-1)):
        live=all_on^removed
        score={}
        for flag,weight,ids in sources:
            if live&flag:
                for p in ids:
                    score[p]=score.get(p,0)+weight
        # Reverse-time iteration fixes first insertion at the latest retained occurrence.
        order=sorted(score,key=score.get,reverse=True)
        if not removed:
            assert order[:3]==original
        for p in original:
            place=order.index(p)+1 if p in score else None
            if worst[p] is not None:
                worst[p]=max(worst[p],place) if place is not None else None
            if place is None or place>3:
                d=removed.bit_count()
                old=distance[p]
                distance[p]=d if old is None else min(d,old)
    assert {str(p):v for p,v in worst.items()}==expected["any_worst"]
    assert [p for p in original if distance[p] is None]==expected["safeall"]
    assert [p for p in original if distance[p] is None or distance[p]>1]==expected["safe1"]
    return Counter("permanent" if v is None else str(v) for v in distance.values())


def main(verify):
    data=load(HERE/"events.json.gz")
    rows=load(HERE/"rows.json.gz")
    outputs={}
    for mode in ("clean","expanded"):
        counts=Counter()
        histogram,over9=Counter(),Counter()
        for s,record in rows[mode+"/H16"].items():
            seq=data[s][mode]
            for j,row in enumerate(record):
                w=seq[max(0,j-15):j+1]
                dist=verify_window(w,row)
                histogram.update(dist)
                counts["windows"]+=1
                counts["masks"]+=1<<(len(w)-1)
                if len(w)>9:
                    counts["long_windows"]+=1
                    counts["long_masks"]+=1<<(len(w)-1)
                    counts["long_windows_with_budget_gap"]+=row["safe1"]!=row["safeall"]
                    over9.update(dist)
        outputs[mode]=dict(counts,minimum_withdrawals=dict(histogram),minimum_withdrawals_over9=dict(over9))
    store("exhaustive.json",outputs,verify)
    print(outputs)


if __name__=="__main__":
    main("--verify" in sys.argv)
