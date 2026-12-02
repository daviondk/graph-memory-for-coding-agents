"""Verify writer/reader snapshots and reconstruct the exact set objectives with bitmaps."""
import argparse
from collections import Counter
from itertools import combinations
from grade import run as score
from predict import ARMS,HERE,read,run as predict,save

def audit(verify):
    pred=read(HERE/"predictions.json.gz")["rows"]
    scores={r["id"]:r for r in read(HERE/"scores.json.gz")}
    summary={}
    for scope in ("card","frontier"):
        counts=Counter()
        winners=[]
        for r in pred:
            p=r["panels"][scope]
            state={f:sum(1<<n for n in r["state"][f]) for f in p["pool"]}
            tails={f:sum(1<<n for n in r["state"][f][-2:]) for f in p["pool"]}
            k=r["slots"]
            if not k:
                assert all(not slate for slate in p["arms"].values())
                continue
            anchor=r["anchor"]
            order=sorted(p["pool"],key=lambda f:-state[f].bit_count())
            candidates=[f for f in order if f!=anchor]
            def value(slate,kind):
                bits=[state[f] for f in slate]
                if kind in ("Cover","TailCover"):
                    merged=0
                    for f in slate:
                        merged|=(state if kind=="Cover" else tails)[f]
                    return merged.bit_count()
                if kind=="AnchorOnly":
                    return sum((b&~bits[0]).bit_count() for b in bits[1:])
                if kind=="Attract":
                    return sum((a&b).bit_count() for a,b in combinations(bits,2))
                if kind=="TailCount":
                    return sum(tails[f].bit_count() for f in slate)
                return sum(b.bit_count() for b in bits)
            slates=[[anchor,*subset] for subset in combinations(candidates,k-1)]
            assert len(slates)==p["combinations"]
            for name in ("Cover","TailCover","Attract","AnchorOnly","Frequency","TailCount"):
                best=max(slates,key=lambda ls:(value(ls,name),value(ls,"Frequency")))
                assert best==p["arms"][name],(r["id"],scope,name)
            freq=p["arms"]["Frequency"]
            diff=value(p["arms"]["Cover"],"Cover")-value(freq,"Cover")
            assert diff>=0
            counts.update(historical_extra=diff,historical_better=diff>0,
                          covered_by_frequency=value(freq,"Cover"),covered_by_cover=value(p["arms"]["Cover"],"Cover"))
            if diff>0:
                paired=scores[r["id"]]["panels"][scope]
                winners.append(paired["Cover"][1]-paired["Frequency"][1])
        summary[scope]=dict(**counts,official_wins_if_more_history=winners.count(1),
                            official_losses_if_more_history=winners.count(-1),
                            official_ties_if_more_history=winners.count(0))
    save("audit.json",summary,verify)
    print(summary)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record-audit",action="store_true")
    args=cli.parse_args()
    predict(True)
    score(True)
    audit(not args.record_audit)
