"""Exhaustive small-world check and explicit ties, unseen keys and equal-cutoff reversals."""
from fractions import Fraction
from itertools import permutations,product
import sys
from reader import CONTRACTS,STRATEGIES,Messages,query
from workload import HERE,store

def slow(history):
    fs=set(f for row in history for f in row)
    def score(f):
        mentions=[(age,len(row),row.index(f)) for age,row in enumerate(reversed(history)) if f in row]
        return (-sum(Fraction(1,n*(2**age)) for age,n,j in mentions),-sum(Fraction(1,n) for age,n,j in mentions),
            min((age,j) for age,n,j in mentions))
    return sorted(fs,key=score)

def one(history):
    expected=slow(history);data=Messages(history);out={}
    for c in CONTRACTS:
        ref=expected[:1] if c=="ordered1" else sorted(expected[:3]) if c=="set3" else expected[:3]
        counts={}
        for m in STRATEGIES:
            answer,ops=query(data.cursor(),c,m)
            assert answer==ref,(history,c,m,answer,ref)
            counts[m]=ops
        out[c]=counts
    return expected,out

def main(verify):
    possible=[r for n in (1,2,3) for r in permutations((1,2,3),n)]
    n=responses=0
    for h in range(4):
        for history in product(possible,repeat=h):
            one(history);n+=1;responses+=12
    assert n==3616
    examples={
        "gap_equal_to_tail_then_tie_reversed_by_full_vote":(("C",),("A","B"),("A","C")),
        "unseen_older_singleton_finishes_first":(("X",),("A","B","C","D","E")),
        "hidden_path_displaces_top3":(("X",),("A","B","C","D")),
        "invisible_when_observed_pool_smaller_than_k":(("C",),("B",),("A",)),
        "tie_inside_set_only":(("A","B","C"),),
    }
    out={}
    for k,h in examples.items():
        rank,cost=one(h);out[k]=dict(chronological=h,rank=rank,work=cost)
    t=out["gap_equal_to_tail_then_tie_reversed_by_full_vote"];assert t["rank"][0]=="C" and t["work"]["ordered1"]["width"][0]==3
    assert out["unseen_older_singleton_finishes_first"]["rank"][0]=="X"
    assert out["hidden_path_displaces_top3"]["rank"][:3]==["X","A","B"]
    assert out["tie_inside_set_only"]["work"]["ordered3"]["full"][4]==1 and out["tie_inside_set_only"]["work"]["set3"]["full"][4]==0
    v=dict(exhaustive_histories=n,synthetic_outputs=responses,additional_cases=out)
    store(HERE/"synthetic.json",v,verify);print(n,responses,len(out))

if __name__=="__main__":main("--verify" in sys.argv)
