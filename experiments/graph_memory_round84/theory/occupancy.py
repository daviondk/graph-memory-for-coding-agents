"""Exact occupancy distribution for distinct ordered words with low-bit tags."""
from collections import Counter
from fractions import Fraction
from functools import lru_cache
from itertools import product
from math import comb, perm, prod


def bits(alternatives):
    return (alternatives - 1).bit_length()


@lru_cache(maxsize=None)
def next_shapes(shape):
    total = Counter()
    for left in product(*(range(k + 1) for k in shape)):
        children = [v for k, n in zip(shape, left) for v in (n, k - n) if v]
        total[tuple(sorted(children))] += prod(comb(k, n) for k, n in zip(shape, left))
    assert sum(total.values()) == 1 << sum(shape)
    return total


def leaves(w, d, start, stop, reply_cap, adaptive):
    if not (1 <= d <= 1 << w and 0 <= start <= stop <= w):
        raise ValueError("invalid alphabet, length or tag widths")
    pending = {(d,): 1}
    for t in range(stop + 1):
        following = Counter()
        for shape, prefixes in pending.items():
            capacity = 1 << (w - t)
            if max(shape) > capacity:
                continue
            done = t == stop or (adaptive and t >= start and t + 1 + bits(max(shape)) > reply_cap)
            if done:
                source_count = prefixes * prod(perm(capacity, k) for k in shape)
                yield t, shape, source_count
            else:
                for child, multiplicity in next_shapes(shape).items():
                    following[child] += prefixes * multiplicity
        pending = following


def totals(w, d, distribution, reply_cap):
    domain = 1 << w
    sources = covered = positive_bits = positive_bytes = positive_multi = overflow = 0
    depth = Counter()
    for t, shape, weight in distribution:
        sources += weight
        depth[t] += weight
        covered += weight * len(shape) * (domain >> t)
        for occupancy in shape:
            length = t + bits(occupancy)
            octets = (length + 7) // 8
            member_queries = weight * occupancy
            positive_bits += member_queries * length
            positive_bytes += member_queries * octets
            positive_multi += member_queries * (octets > 1)
            overflow += member_queries * (length > reply_cap)
    assert sources == perm(domain, d)
    hits = sources * d
    return {"sources": sources, "source_query_pairs": sources * domain, "possible_pairs": covered,
            "positive_pairs": hits, "positive_payload_bits": positive_bits, "positive_payload_bytes": positive_bytes,
            "positive_multibyte_pairs": positive_multi, "positive_over_budget": overflow,
            "depth_sources": {str(t): n for t, n in sorted(depth.items())}}


def metrics(w, d, counts):
    n = 1 << w
    covered, all_pairs, hits = (counts[k] for k in ("possible_pairs", "source_query_pairs", "positive_pairs"))
    return {"coverage": Fraction(covered, all_pairs), "conditional_miss_lookup": Fraction(covered-hits, all_pairs-hits),
            "positive_bytes": Fraction(counts["positive_payload_bytes"], hits),
            "multibyte_hit_probability": Fraction(counts["positive_multibyte_pairs"], hits),
            "mean_framed_octets": Fraction(16 * covered + counts["positive_payload_bytes"], all_pairs),
            "positive_bits": Fraction(counts["positive_payload_bits"], hits),
            "lower_one_byte": Fraction(d * perm(n, d), 256 * n ** d)}
