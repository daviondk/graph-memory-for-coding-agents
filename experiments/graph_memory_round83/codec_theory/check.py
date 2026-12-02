"""Exhaustive zero-error certificates on finite alphabets, using only the standard library."""
import argparse
from collections import Counter, defaultdict
from itertools import permutations
import json
from math import perm
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = ((1, 2), (2, 4), (3, 5))


def sketch(source):
    return tuple(source[0] ^ address for address in source[1:])


def decode(deltas, query, ordinal):
    if ordinal is None:
        return None
    offsets = (0, *deltas)
    anchor = query ^ offsets[ordinal]
    return tuple(anchor ^ offset for offset in offsets)


def ceil_log2(value):
    return (value - 1).bit_length()


def bounds(width, length):
    domain = 1 << width
    positives = length * perm(domain - 1, length - 1)
    cache_bits = width * (length - 1)
    lower = max(0, ceil_log2(positives) - cache_bits)
    return positives, lower, ceil_log2(length)


def enumerate_panel(width, length):
    domain = 1 << width
    classes = defaultdict(list)
    for source in permutations(range(domain), length):
        classes[sketch(source)].append(source)
    assert len(classes) == perm(domain - 1, length - 1)

    queries = hits = misses = 0
    positives_per_query = Counter()
    for deltas, members in classes.items():
        assert len(members) == domain
        assert {source[0] for source in members} == set(range(domain))
        # Build the server lookup independently from the XOR computation.
        index = {source: {value: i for i, value in enumerate(source)} for source in members}
        for query in range(domain):
            recovered = {}
            for source in members:
                ordinal = index[source].get(query)
                answer = decode(deltas, query, ordinal)
                queries += 1
                if query in source:
                    hits += 1
                    positives_per_query[query] += 1
                    assert ordinal == source.index(query) and answer == source
                    assert ordinal not in recovered
                    recovered[ordinal] = answer
                else:
                    misses += 1
                    assert ordinal is None and answer is None
            assert set(recovered) == set(range(length))
            assert len(set(recovered.values())) == length

    positives, lower, upper = bounds(width, length)
    assert positives_per_query == {query: positives for query in range(domain)}
    sources = perm(domain, length)
    assert sources == sum(len(members) for members in classes.values())
    assert (queries, hits, misses) == (sources * domain, sources * length, sources * (domain - length))
    return dict(width=width, length=length, sources=sources, sketches=len(classes),
                sources_per_sketch=domain, alternatives_per_sketch_and_query=length,
                queries=queries, hits=hits, misses=misses, positives_per_query=positives,
                any_sketch_converse_bits=lower, xor_positive_bits=upper)


def integer_certificates():
    width = 52
    domain = 1 << width
    widths = []
    for length in range(1, 21):
        positives, lower, upper = bounds(width, length)
        assert lower == upper
        cache_bits = width * (length - 1)
        assert positives <= (1 << (cache_bits + upper))
        if upper:
            assert positives > (1 << (cache_bits + upper - 1))
        widths.append(dict(length=length, cache_bits=cache_bits, positive_bits=upper,
                           positives_per_query=str(positives)))
    # d^2(d-1)<2N is a sufficient condition for the *integer alphabet* lower bound.
    # The left-hand side is increasing, so adjacent integer witnesses certify the interval.
    low, high = 1, domain
    while high - low > 1:
        mid = (low + high) // 2
        if mid * mid * (mid - 1) < 2 * domain:
            low = mid
        else:
            high = mid
    assert low * low * (low - 1) < 2 * domain <= high * high * (high - 1)
    return dict(width=width, exact_small=widths, sufficient_through=low,
                last_product=low * low * (low - 1), twice_domain=2 * domain,
                next_product=high * high * (high - 1))


def example():
    offsets = (1, 2)
    query = 3
    sources = [decode(offsets, query, ordinal) for ordinal in range(3)]
    assert sources == [(3, 2, 1), (2, 3, 0), (1, 0, 3)]
    assert all(sketch(source) == offsets for source in sources)
    assert sketch((0, 1, 2)) == offsets and query not in (0, 1, 2)
    # Dense domains can store a whole sequence in the sketch using its permutation rank.
    all_orders = list(permutations(range(4)))
    cache_bits = 2 * (4 - 1)
    assert len(all_orders) <= 1 << cache_bits
    for cache, order in enumerate(all_orders):
        for address in range(4):
            assert address in order and all_orders[cache] == order
    return dict(width=2, deltas=list(offsets), query=query, by_ordinal=list(map(list, sources)),
                miss=[0, 1, 2], dense_domain_example=dict(width=2, length=4, cache_bits=cache_bits,
                possible_orders=len(all_orders), achievable_positive_bits=0, xor_positive_bits=2))


def compute():
    panels = [enumerate_panel(width, length) for width, largest in FIXTURES
              for length in range(1, largest + 1)]
    totals = {key: sum(panel[key] for panel in panels)
              for key in ("sources", "sketches", "queries", "hits", "misses")}
    return dict(domain_checks=panels, totals=totals, certificates=integer_certificates(), example=example())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--out", type=Path, help="write a new JSON result file")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O so that all exact checks execute")
    result = compute()
    if args.verify:
        assert json.loads((HERE / "results.json").read_text(encoding="utf-8")) == result
    else:
        with args.out.open("x", encoding="utf-8", newline="\n") as output:
            json.dump(result, output, ensure_ascii=False, indent=2)
            output.write("\n")
    print(result["totals"], "sufficient through", result["certificates"]["sufficient_through"])


if __name__ == "__main__":
    main()
