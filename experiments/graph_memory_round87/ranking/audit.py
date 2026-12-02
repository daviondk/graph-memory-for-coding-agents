"""Independently re-rank the held-out events from literal sets, times and published weights."""
import argparse
from collections import Counter
import gzip
import json
from math import log1p
from pathlib import Path


HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1] / "graph_memory_round86/adaptive_read/correction"


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix==".gz" else path.read_bytes())


def rows_at(events, cut, weights):
    searches, reads = events
    observed = [r for t,r in searches if t<=cut]
    seen = [f for s,e,f in reads if searches[0][0]<s and e<cut]
    recent = list(dict.fromkeys(reversed(seen)))
    pool = list(dict.fromkeys(f for r in reversed(observed) for f in r))
    scores = {m:{} for m in weights}
    freq,pos = {},{}
    nonzero = False
    for rank,f in enumerate(pool,1):
        history = [(i,r.index(f)+1,len(r)) for i,r in enumerate(reversed(observed)) if f in r]
        age,k,width = history[0]
        j = []
        a = set(observed[-1])-{f}
        for lag,_,_ in history:
            if lag:
                b = set(observed[-1-lag])-{f}
                union = a | b
                j.append((len(a & b)/len(union) if union else 0.0,lag))
        strongest = max([score for score,lag in j],default=0)
        nonzero |= strongest>0
        vals=dict(current=int(age==0),recency=1/(1+age),log_age=log1p(age),
                  log_count=log1p(len(history)),last_position_inverse=1/k,
                  best_position_inverse=1/min(z[1] for z in history),inverse_last_width=1/width,
                  inverse_search_rank=1/rank,log_confirmed_opens=log1p(seen.count(f)),
                  inverse_distinct_open_rank=1/(1+recent.index(f)) if f in recent else 0,
                  max_jaccard=strongest,current_x_max_jaccard=strongest*int(age==0),
                  max_age_weighted_jaccard=max([s/(1+i) for s,i in j],default=0),
                  sum_age_weighted_jaccard=sum(s/(1+i) for s,i in j))
        for m,w in weights.items():
            scores[m][f] = sum(w[k]*vals[k] for k in w)
        freq[f]=len(history)
        pos[f]=sum(1/((1+lag)*p) for lag,p,_ in history)
    def top(d):
        return sorted(pool,key=lambda f:-d[f])[:5]
    return pool,dict(Latest=observed[-1][:5],Search=pool[:5], Frequency=top(freq), Position=top(pos),
                     Flat=top(scores["Flat"]),Graph=top(scores["Graph"])), nonzero


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect",action="store_true")
    args=cli.parse_args()
    if not __debug__:
        cli.error("run without -O")
    raw=read(SOURCE/"native.json.gz")
    report=read(HERE/"results.json")
    weights={m:z["weights"] for m,z in report["train"]["fits"].items()}
    targets=read(HERE/"queries.json.gz")
    meta=read(HERE/"tasks.json.gz")
    assert set(meta)==set(targets)
    diagnostics={}
    for sid,rows in targets.items():
        event=raw[sid]
        counts=diagnostics.setdefault(meta[sid]["panel"],Counter())
        first=[]
        for i,(cut,_) in enumerate(event[0]):
            stop=event[0][i+1][0] if i+1<len(event[0]) else float("inf")
            interval=sorted((s,e,f) for s,e,f in event[1] if cut<s<stop)
            if interval:
                first.append((cut,*interval[0]))
        assert len(rows)==len(first)
        for (t,s,_,gold),ev in zip(first,rows):
            pool,order,nonzero=rows_at(event,t,weights)
            assert [t,s,len(pool)]==ev[:3]
            ranks=[top.index(gold)+1 if gold in top else 0 for top in order.values()]
            assert ranks+[int(gold in pool)]==ev[3:]
            counts["targets"]+=1
            counts["nonzero_overlap"]+=nonzero
            counts["flat_graph_order_changed"]+=order["Flat"]!=order["Graph"]
            counts["flat_graph_set_changed"]+=set(order["Flat"])!=set(order["Graph"])
            counts["flat_graph_gold_rank_changed"]+=ranks[-1]!=ranks[-2]
            counts["wins_flat_vs_search"]+=gold in order["Flat"] and gold not in order["Search"]
            counts["losses_flat_vs_search"]+=gold not in order["Flat"] and gold in order["Search"]
    path=HERE/"audit.json"
    if args.collect:
        with path.open("x",encoding="utf-8",newline="\n") as f:
            f.write(json.dumps(diagnostics,indent=2,sort_keys=True)+"\n")
    else:
        assert read(path)==diagnostics
    print(json.dumps(diagnostics,sort_keys=True))


if __name__=="__main__":
    main()
