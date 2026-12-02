"""Prespecified balanced order; independent of all outcomes and runtimes."""
from itertools import permutations
import random

NAMES=("PlusByte","UniformParts","Fused")
ORDERS=tuple(permutations(NAMES))
SEED=850727


def schedule(catalog):
    keys=sorted(catalog)
    index={k:i for i,k in enumerate(keys)}
    rng=random.Random(SEED)
    for rep in range(12):
        visits=keys.copy()
        rng.shuffle(visits)
        for key in visits:
            phases=["query","stream"]
            if rep<6 and catalog[key]["panel"]=="Cursor3":
                phases.append("hot")
            rng.shuffle(phases)
            for phase in phases:
                shift={"query":0,"stream":3,"hot":1}[phase]
                order=(index[key]+rep+shift)%len(ORDERS)
                yield rep,key,phase,order

