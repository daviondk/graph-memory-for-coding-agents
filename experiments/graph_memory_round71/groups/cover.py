"""Exact cover with triples as attainable rank one under paired event withdrawals."""
from collections import Counter
import itertools
import random
import sys
from group_rank import HERE, ranking, source_mask, subsets
from data import save


def encode(n, triples):
    # Rival address a_e is 1+e, b_e is 1+n+e. Fresh padding never votes twice.
    width = 2*n-2
    dummy = itertools.count(2*n+1)
    target = 0
    a = list(range(1, n+1))
    b = list(range(n+1, 2*n+1))
    rows, bundles = [], []
    def add(files):
        values = list(files) + list(itertools.islice(dummy, width-len(files)))
        assert len(values) == len(set(values)) == width
        rows.append((width, values))
    for triple in triples:
        assert len(set(triple)) == 3 and set(triple) <= set(range(n))
        offset = len(rows)
        add([target] + [a[e] for e in range(n) if e not in triple] + b)
        add([b[e] for e in triple])
        bundles.append(3 << offset)
    fixed = 3 << len(rows)
    add(a)
    add([target] + a)
    return rows, bundles, fixed


def validate(n, triples):
    es, bs, fixed = encode(n, triples)
    wins = 0
    nworlds = 1 << len(bs)
    for chosen in subsets(nworlds-1):
        frequencies = Counter(e for i, t in enumerate(triples) if chosen >> i & 1 for e in t)
        cover = all(frequencies[e] == 1 for e in range(n))
        result = ranking(es, fixed | source_mask(bs, chosen), 1)
        assert (result == (0,)) == cover, (n, triples, chosen)
        wins += cover
    return dict(instances=1, with_cover=int(wins > 0), without_cover=int(wins == 0),
                legal_masks=nworlds, cover_masks=wins)


def main():
    rng = random.Random(7102)
    result = {}
    for n, length in ((3, 1), (6, 6), (9, 9)):
        totals = Counter()
        avail = list(itertools.combinations(range(n), 3))
        for i in range(50):
            parts = list(range(n))
            rng.shuffle(parts)
            required = [tuple(sorted(parts[j:j+3])) for j in range(0,n,3)] if i % 2 == 0 else []
            choices = required + rng.sample([x for x in avail if x not in required], length-len(required))
            totals.update(validate(n, choices))
        result[str(n)] = dict(totals)
    save(HERE / "cover.json", result, "--verify" in sys.argv)
    print(result)


if __name__ == "__main__":
    main()
