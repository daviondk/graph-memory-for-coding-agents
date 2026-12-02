"""Test exact-position hardness with explicit source lists and report finite real supports."""
from collections import Counter
from fractions import Fraction
from itertools import combinations
import json
from pathlib import Path
from random import Random
import sys

HERE = Path(__file__).resolve().parent


def rank(events, mask, target, uniform=False):
    votes = Counter()
    latest = {}
    for j, ids in enumerate(events):
        if not (mask >> j) & 1:
            continue
        weight = 1 if uniform else Fraction(1, len(ids))
        for i, p in enumerate(ids):
            votes[p] += weight
            latest[p] = (-j, i)
    if target not in votes:
        return None
    order = sorted(votes, key=lambda p:(-votes[p], latest[p]))
    return order.index(target)+1


def construct(m, family):
    # 0 is p, 1..m are elements. Every private counter is distinct.
    length = m+1
    mandatory = list(range(1+m+length*len(family)))
    width = len(mandatory)
    new = width
    events = []
    for i, triple in enumerate(family):
        a = 1+m+i*length
        ids = [e+1 for e in triple] + list(range(a,a+length))
        padding = width-len(ids)
        ids.extend(range(new,new+padding))
        new += padding
        events.append(ids)
    events.append(mandatory)
    assert all(len(v)==width==len(set(v)) for v in events)
    return events


def trial(m, fam):
    events = construct(m, fam)
    n = len(fam)
    target_rank = 1+(m//3)*(m+1)+m
    supports = set()
    for mask in range(1<<n):
        chosen = [f for j,f in enumerate(fam) if (mask>>j)&1]
        union = set().union(*chosen)
        actual = rank(events, (1<<n)|mask, 0, uniform=True)
        assert actual == 1+len(chosen)*(m+1)+len(union)
        supports.add(actual)
    covers = any(len(set().union(*selected)) == m for selected in combinations(fam,m//3))
    assert covers == (target_rank in supports)
    return dict(m=m,n=n,family=fam,worlds=1<<n,exact_cover=covers,requested=target_rank,ranks=sorted(supports))


def research():
    rng = Random(71107)
    trials = []
    for m in (6,9):
        pool = list(combinations(range(m),3))
        for i in range(50):
            forced = [(j,j+1,j+2) for j in range(0,m,3)] if i%2==0 else []
            n = rng.randint(max(1,len(forced)),8)
            fam = forced + rng.sample([t for t in pool if t not in forced], n-len(forced))
            trials.append(trial(m,fam))
    scenes = {}
    examples = json.loads((HERE.parent/"groups/results.json").read_bytes())["examples"]
    for k,row in examples.items():
        events = [ps for width,ps in row["events"]]
        blocks = row["blocks"]
        mandatory = sum(bits for j,bits in enumerate(blocks) if (row["required"]>>j)&1)
        grouped = {sum(b for j,b in enumerate(blocks) if (s>>j)&1) for s in range(1<<len(blocks))}
        active = [s for s in range(1<<len(events)) if s&mandatory==mandatory]
        scenes[k] = {}
        for mode, masks in (("independent",active),("grouped",[s for s in active if s in grouped])):
            values = [rank(events,s,row["file"]) for s in masks]
            scenes[k][mode] = dict(present=sorted({v for v in values if v is not None}), absent=None in values)
    return dict(trials=trials,worlds=sum(t["worlds"] for t in trials),positive=sum(t["exact_cover"] for t in trials),scenes=scenes)


if __name__ == "__main__":
    result=research()
    path=HERE/"results.json"
    payload=(json.dumps(result,sort_keys=True,separators=(",",":"))+"\n").encode()
    if "--verify" in sys.argv:
        assert path.read_bytes()==payload
    else:
        path.write_bytes(payload)
    print(result["worlds"],result["positive"],result["scenes"])
