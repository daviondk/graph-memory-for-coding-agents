"""Independent per-address certificate reconstruction and a traceable failure of latest-only scoring."""
from collections import Counter
import sys
from pathlib import Path
from certificate import classify
from data import R69,read,save
from fractions import Fraction

HERE=Path(__file__).resolve().parent


def run():
    data=read(R69/"reachability/swe.json.gz")
    count=Counter()
    example=None
    for sid,seq in data.items():
        for end in range(1,len(seq)+1):
            window=seq[max(0,end-16):end]
            fixed={len(window)-1}
            for p in {p for _,_,ps in window for p in ps}:
                support=[i for i,(_,_,paths) in enumerate(window) if p in paths]
                floor=max([i for i in fixed if i in support],default=-1)
                js=[j for j in support if j>=floor]
                def row(j):
                    mask=fixed|{i for i in support if i<=j}
                    scores=Counter()
                    ties={}
                    for i in sorted(mask):
                        event,d,ps=window[i]
                        for pos,q in enumerate(ps):
                            scores[q]+=Fraction(1,d)
                            ties[q]=(i,-pos)
                    order=sorted(scores,key=lambda q:(scores[q],ties[q]),reverse=True)
                    return dict(last=window[j][0],rank=order.index(p)+1,strict=sum(v>scores[p] for v in scores.values()),
                                kept=[window[i][0] for i in sorted(mask)],top3=order[:3])
                last=row(js[-1])
                count["addresses"]+=1
                if last["rank"]<=3 or last["strict"]>=3:
                    continue
                count["boundary"]+=1
                if len(js)==1:
                    count["single_admissible_latest"]+=1
                    continue
                count["needs_earlier_rank"]+=1
                for j in js[:-1]:
                    prev=row(j)
                    count["earlier_rank_calls"]+=1
                    if prev["rank"]<=3:
                        count["rescued"]+=1
                        if example is None:
                            example=dict(episode=sid,window=window,mandatory_events=[window[-1][0]],candidate=p,
                                         final=last,witness=prev)
                        break
    return dict(counts=dict(count),example=example)


if __name__=="__main__":
    facts=run()
    save(HERE/"example.json",facts,"--verify" in sys.argv)
    print(facts["counts"],{k:v for k,v in facts["example"].items() if k!="window"})
