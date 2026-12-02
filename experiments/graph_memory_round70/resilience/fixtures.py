"""Fixed constructive checks and deterministic randomized denominators for the independent oracle."""
from random import Random


def fixed():
    # Eight independent supports keep F1 ahead of the three mandatory ties.
    reinforced=[(2,(1,10+j)) for j in range(8)]+[(4,(2,3,4,1))]
    # If any support remains F1 beats each rival individually.
    absence=[(1,(1,)) for _ in range(6)]+[(3,(2,3,4))]
    tie=[(4,(2,3,4,1)),(4,(1,2,3,4))]
    return [("eight-retractions",tuple(reinforced),1<<8,3),
            ("absence-only",tuple(absence),1<<6,3),("earlier-tie",tuple(tie),1,3)]


def random_cases():
    rng=Random(700310)
    for i in range(360):
        size=rng.randrange(1,9)
        alphabet=list(range(1,rng.randrange(3,12)))
        events=[]
        for _ in range(size):
            ids=tuple(rng.sample(alphabet,rng.randint(1,min(6,len(alphabet)))))
            # Arbitrary positive rational votes 1/d, independent of list length.
            events.append((rng.choice((1,2,3,4,5,7,9,10,12,17)),ids))
        yield i,tuple(events),rng.randrange(1<<size),rng.randint(1,min(5,len(alphabet)))
