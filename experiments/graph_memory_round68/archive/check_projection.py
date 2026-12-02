"""Independent exact subset search for a window with withdrawal and optional historical refill."""
import argparse
from collections import Counter
from fractions import Fraction
from itertools import combinations
from pathlib import Path
import random

from project import HERE, options
from measure import load, write


def domains(num_cold, total):
    cold = list(range(num_cold))
    hot = list(range(num_cold,total))
    family = set()
    for remain in range(len(hot)+1):
        for chosen in combinations(hot,remain):
            family.add(tuple(chosen))
            family.add(tuple((cold+list(chosen))[-3:]))
    return sorted(family)


def literal(events, width, family):
    result = []
    for kept in family:
        scores = {}
        for i in reversed(kept):
            denominator, members = events[i]
            for p in members:
                scores[p] = scores.get(p, 0) + Fraction(1, denominator)
        result.append(tuple(sorted(scores, key=scores.get, reverse=True)[:width]))
    return result


def enumeration(events, width, family, unrestricted):
    expected = literal(events, width, family)
    winners = {p for prefix in expected for p in prefix}
    loc = [(i,p) for i,(_,group) in enumerate(events) for p in group if unrestricted or p in winners]
    for k in range(len(winners), len(loc)+1):
        for selected in combinations(loc,k):
            if not winners.issubset({p for _,p in selected}):
                continue
            ls = [[] for _ in events]
            for i,p in selected:
                ls[i].append(p)
            test = tuple((d, tuple(group)) for (d,_),group in zip(events,ls,strict=True))
            if literal(test,width,family) == expected:
                return k
    raise AssertionError("Original input is feasible")


def check_records():
    panels = {}
    saved = load(HERE/"projection-records.json.gz")
    for name,records in saved.items():
        seen = set()
        stats = Counter()
        for width,cold,full,compact,lower,upper in records.values():
            events = tuple((d,tuple(ps)) for _,d,ps in full)
            projected = tuple((d,tuple(ps)) for d,ps in compact)
            family = domains(cold, len(events))
            for (d,ps),(d2,qs) in zip(events, projected, strict=True):
                assert d == d2 and tuple(p for p in ps if p in qs) == qs
            assert literal(events,width,family) == literal(projected,width,family)
            assert lower == upper == sum(len(q) for _,q in projected)
            key = (events,width,cold)
            if key not in seen:
                unrestricted = sum(len(ps) for _,ps in events) <= 10
                assert upper == enumeration(events,width,family,unrestricted)
                seen.add(key)
                stats["unrestricted_unique"] += unrestricted
            stats["versions"] += 1
        stats["brute_force_unique"] = len(seen)
        panels[name] = dict(stats)
    return panels


def adversarial():
    rng = random.Random(68158)
    counts,examples = Counter(),{}
    for _ in range(360):
        cold = rng.randrange(1,4)
        width = rng.randrange(1,3)
        events = []
        for i in range(cold+3):
            members = tuple(rng.sample((1,2,3),rng.randrange(3)))
            events.append((rng.randint(max(1,len(members)),5),members))
        events = tuple(events)
        family = domains(cold, len(events))
        expected = literal(events,width,family)
        _, banks, sol = options(events,cold,width)
        assert sol.lower == sol.upper == enumeration(events,width,family,True)
        assert literal(sol.events,width,family) == expected
        for mode,bank in banks.items():
            wrong = literal(bank,width,family) != expected
            if wrong:
                counts[mode+"_wrong"] += 1
                examples.setdefault(mode,dict(events=events,cold=cold,width=width))
        counts["trials"] += 1
    return dict(counts=dict(counts),first_disagreements=examples)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    facts = dict(real=check_records(),synthetic=adversarial())
    write(HERE/"projection-audit.json",facts,args.verify)
    print(facts["real"], facts["synthetic"]["counts"])
