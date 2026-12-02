"""Check certificates against every completion in compact finite sets of rankings."""
from collections import defaultdict
from itertools import permutations, product

from archive import Archive, METHODS, replay


def exact(lists):
    from fractions import Fraction
    scores=defaultdict(Fraction)
    for row in lists:
        for i,k in enumerate(row):
            scores[k]+=Fraction(1,61+i)
    return tuple(sorted(scores,key=lambda f:(-scores[f],f))[:2])


def audit(methods=METHODS):
    worlds=prefixes=stops=early=0
    for lengths in [(2,2),(2,1,2),(3,2)]:
        possibilities=[list(permutations(range(4),n)) for n in lengths]
        groups=defaultdict(set)
        claims={}
        for rows in product(*possibilities):
            worlds+=1
            truth=exact(rows)
            archive=Archive(rows)
            for m in methods:
                states=[]
                replay(archive,m,1,2,states)
                for method,ns,d,packet,answer in states:
                    key=(method,ns,d,packet)
                    groups[key].add(truth)
                    if answer is not None:
                        predicted=tuple(answer)
                        assert predicted==truth
                        assert claims.setdefault(key,predicted)==predicted
        for key,pred in claims.items():
            assert groups[key]=={pred}
            early+=key[2]<max(lengths)
        stops+=len(claims)
        prefixes+=len(groups)
    assert early
    return dict(worlds=worlds,distinct_prefixes=prefixes,certified=stops,early=early)

if __name__=="__main__":
    print(audit())
