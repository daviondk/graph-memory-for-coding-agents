"""Verify minimal one-batch point disclosure by comparing every indistinguishable pair of worlds."""
from collections import Counter
import itertools
import json
from pathlib import Path
import sys

N=4
K=2
IDS=range(N)


def output(values, priority):
    ranked=sorted(IDS,key=lambda i:(values[i],priority[i],-i),reverse=True)[:K]
    return tuple((i,values[i]) for i in ranked)


def verify():
    intervals=list(itertools.combinations_with_replacement(range(3),2))
    counts=Counter()
    for bounds in itertools.product(intervals,repeat=N):
        lower,upper=zip(*bounds)
        worlds=list(itertools.product(*(range(lo,hi+1) for lo,hi in bounds)))
        for priority in itertools.permutations(IDS):
            threshold=sorted(((lower[i],priority[i],-i) for i in IDS),reverse=True)[K-1]
            ask={i for i in IDS if lower[i]!=upper[i] and (upper[i],priority[i],-i)>threshold}
            indispensable=set()
            seen=[{} for _ in IDS]
            for world in worlds:
                actual=output(world,priority)
                filled=[world[i] if i in ask else lower[i] for i in IDS]
                assert output(filled,priority)==actual
                for i in IDS:
                    others=world[:i]+world[i+1:]
                    prev=seen[i].setdefault(others,actual)
                    if prev!=actual:
                        indispensable.add(i)
            assert ask==indispensable
            counts.update(interval_orders=1,admissible_worlds=len(worlds),
                          queried_coordinates=len(ask),invariant_coordinates=N-len(ask))
    # A revived ID with a past score can never be classified as new solely by its numeric address
    # when address allocation is arbitrary. Here ID 50 existed with score 4 before the checkpoint.
    counterexample=dict(previously_seen=[0,50],unsafe_cardinality_watermark=2,
                        older_score=4,new_increment=1,claimed_if_mark_means_new=1,truth=5)
    assert counterexample["truth"]!=counterexample["claimed_if_mark_means_new"]
    return dict(counts=dict(counts),nonmonotone_namespace=counterexample)


if __name__=="__main__":
    result=verify()
    path=Path(__file__).with_name("minimality.json")
    if "--verify" in sys.argv:
        assert json.loads(path.read_bytes())==result
    else:
        path.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    print(result["counts"])
