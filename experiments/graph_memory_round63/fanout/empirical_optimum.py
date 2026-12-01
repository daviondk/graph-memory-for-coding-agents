"""Independently compare two posterior risks with exact exhaustive set search."""
import argparse
from fractions import Fraction
from itertools import combinations, combinations_with_replacement
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
PARTNERS=range(4)
EVENTS=[set(c) for size in range(1,5) for c in combinations(PARTNERS,size)]


def run():
    counts=dict(windows=0,problems=0,feasible_recommendations=0,disjoint_optima=0)
    example=None
    for length in range(1,5):
        for window in combinations_with_replacement(range(len(EVENTS)),length):
            events=[EVENTS[i] for i in window]
            counts["windows"]+=1
            # One risk conditions on presence, the other on observing f after drawing an anchor.
            posterior=[[Fraction(1,length)]*length,
                       [Fraction(1,1+len(s)) for s in events]]
            posterior[1]=[v/sum(posterior[1]) for v in posterior[1]]
            linear=[[sum((Fraction(1,len(s)*(1 if mode==0 else len(s)+1))
                          for s in events if i in s),Fraction()) for i in PARTNERS]
                    for mode in (0,1)]
            for k in (1,2):
                counts["problems"]+=1
                choices=list(combinations(PARTNERS,k))
                gains=[{c:sum(w*Fraction(len(set(c)&s),len(s))
                              for s,w in zip(events,weights,strict=True)) for c in choices}
                       for weights in posterior]
                counts["feasible_recommendations"]+=len(choices)*2
                top=[]
                for mode in (0,1):
                    chosen=tuple(sorted(sorted(PARTNERS,key=lambda i:(-linear[mode][i],i))[:k]))
                    opt=max(gains[mode].values())
                    assert gains[mode][chosen]==opt
                    top.append({c for c,v in gains[mode].items() if v==opt})
                if top[0].isdisjoint(top[1]):
                    counts["disjoint_optima"]+=1
                    if example is None:
                        example=dict(other_files=[sorted(s) for s in events],k=k,
                                     presence_optima=sorted(top[0]),observed_optima=sorted(top[1]),
                                     values={"/".join(map(str,c)):[str(g[c]) for g in gains] for c in choices})
    assert example is not None
    return dict(counts=counts,strict_example=example)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    output=(json.dumps(run(),sort_keys=True,indent=2)+"\n").encode()
    log=HERE/"empirical-optimum.json"
    if args.verify:
        assert log.read_bytes()==output
    else:
        log.write_bytes(output)
    print(json.loads(output)["counts"])
