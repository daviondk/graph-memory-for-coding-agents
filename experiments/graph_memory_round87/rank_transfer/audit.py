"""Cross-check certificates for an ordered top five in a finite three-source universe."""
import argparse
from collections import Counter
from fractions import Fraction
from itertools import permutations, product
import sys
from prepare import HERE, persist

sys.path.insert(0, str(HERE.parent / "official"))
from archive import Archive, replay

RULES = ("nra", "floor", "count_tail")


def check():
    source_sets = [(0, 1, 2, 3), (0, 2, 3, 4), (1, 2, 4, 5)]
    possibilities = [list(permutations(fields)) for fields in source_sets]
    seen = {}
    certified = {}
    worlds = 0
    tied_truths = 0
    early_worlds = Counter()
    for lists in product(*possibilities):
        worlds += 1
        scores = Counter()
        for source in lists:
            for rank, f in enumerate(source, 1):
                scores[f] += Fraction(1, 60 + rank)
        truth = tuple(sorted(scores, key=lambda x: (-scores[x], x))[:5])
        tied_truths += len(set(scores.values())) < len(scores)
        storage = Archive(lists)
        stop = {}
        for rule in RULES:
            timeline = []
            replay(storage, rule, 1, 5, timeline)
            for _, lens, turn, packet, top in timeline:
                key = (rule, turn, packet)
                if key not in seen:
                    seen[key] = truth
                elif seen[key] != truth:
                    seen[key] = None
                if top is not None:
                    assert tuple(top) == truth
                    assert certified.setdefault(key, truth) == truth
                    stop.setdefault(rule, turn)
            early_worlds[rule] += stop[rule] < 4
        assert stop["floor"] == stop["count_tail"]
    assert worlds == 24 ** 3
    assert sum(early_worlds.values()) and tied_truths
    assert all(seen[key] == claim for key, claim in certified.items())
    return dict(worlds=worlds, tied_scores=tied_truths, k=5, possible_files=6,
                groups=len(seen), certificates=len(certified), early_worlds=dict(early_worlds))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect", action="store_true")
    args = cli.parse_args()
    if not __debug__:
        cli.error("run without -O")
    audit = check()
    persist("certificate_audit.json", audit, not args.collect)
    print(audit)
