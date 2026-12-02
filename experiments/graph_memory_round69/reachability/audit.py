"""Independent exact rational vote enumeration for exhaustive and random small inputs."""
import argparse
from collections import Counter
from fractions import Fraction
from itertools import permutations,product
import random

from bank import HERE,save
from reach import closure,heads,latest,postings


def all_winners(events,k):
    found=set()
    for bits in product((False,True),repeat=len(events)):
        first={}
        scores=Counter()
        for i,(yes,(den,paths)) in enumerate(zip(bits,events,strict=True)):
            if yes:
                for pos,p in enumerate(paths):
                    first[p]=(-i,pos)
                    scores[p]+=Fraction(1,den)
        found.update(sorted(scores,key=lambda p:(-scores[p],first[p]))[:k])
    return found


def run():
    stats=Counter()
    examples={}
    def one(events,k):
        expected=all_winners(events,k)
        assert expected==closure(events,k)==postings(events,k)
        stats["trials"]+=1
        stats["masks"]+=2**len(events)
        for tag,test in (("head",heads(events,k)),("latest",latest(events,k))):
            if test!=expected:
                stats[tag+"_incorrect"]+=1
                examples.setdefault(tag,dict(events=[[d,list(ps)] for d,ps in events],k=k,winners=sorted(expected),shortcut=sorted(test)))
    domain=[(),(1,),(2,)]+list(permutations((1,2)))
    for n in range(4):
        for seq in product(domain,repeat=n):
            for k in range(3):
                one(tuple((max(1,len(ps)),ps) for ps in seq),k)
    rng=random.Random(69013)
    for i in range(250):
        events=[]
        for _ in range(rng.randrange(1,10)):
            ps=tuple(rng.sample(range(1,9),rng.randrange(6)))
            events.append((rng.randint(max(len(ps),1),20),ps))
        one(events,rng.randint(1,5))
    return dict(counts=dict(stats),examples=examples)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts=run()
    save(HERE/"audit.json",facts,args.verify)
    print(facts["counts"],facts["examples"])
