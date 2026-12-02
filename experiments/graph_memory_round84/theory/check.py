"""Combinatorial certificate and independently packed-code verification for R84."""
import argparse
from collections import Counter
from fractions import Fraction
from itertools import combinations, permutations
import json
from math import comb, factorial, perm
from pathlib import Path
from random import Random

from occupancy import bits, leaves, metrics, totals

HERE = Path(__file__).resolve().parent
MODES = {"Fixed5": (5, 5, False), "Fixed8": (8, 8, False), "Adaptive": (5, 8, True)}


def direct_depth(source, start, stop, cap, adaptive):
    t = start
    while t < stop:
        counts = Counter(x % (1 << t) for x in source)
        if adaptive and t + 1 + bits(max(counts.values())) > cap:
            break
        t += 1
    return t


def encode(source, w, start, stop, cap, adaptive):
    d = len(source)
    t = direct_depth(source, start, stop, cap, adaptive)
    assert 2 * t <= w
    fields = [((x >> plane) & 1, 1) for plane in range(t) for x in source]
    high = [x >> t for x in source]
    delta = [y ^ high[0] for y in high]
    fields += [(a, w - t) for a in delta[1:-1]]
    fields.append((delta[-1] >> t, w - 2 * t))
    packed = 0
    for field, size in fields:
        assert 0 <= field < 1 << size
        packed = (packed << size) | field
    assert sum(size for _, size in fields) == (d - 1) * w
    return packed, t, delta[-1] % (1 << t)


def unpack_code(packed, w, d, start, stop, cap, adaptive):
    remaining = (d - 1) * w
    def read(count):
        nonlocal remaining
        remaining -= count
        return (packed >> remaining) % (1 << count)
    tags = [0] * d
    t = 0
    while t < stop:
        if t >= start and adaptive and t + 1 + bits(max(Counter(tags).values())) > cap:
            break
        for i in range(d):
            tags[i] += read(1) << t
        t += 1
    deltas = [0] + [read(w - t) for _ in range(d - 2)] + [read(w - 2 * t) << t]
    assert remaining == 0
    return t, tags, deltas


def issue(query, source, parsed, missing):
    t, tags, deltas = parsed
    candidates = [i for i, tag in enumerate(tags) if tag == query % (1 << t)]
    if not candidates:
        return False, None, (), 0
    if query not in source:
        return True, None, (), 0
    j = source.index(query)
    rank_bits = bits(len(candidates))
    reply = (missing << rank_bits) | candidates.index(j)
    reply_size = t + rank_bits
    blob = reply.to_bytes((reply_size + 7) // 8, "big")
    receipt = int.from_bytes(blob, "big")
    complete = list(deltas)
    complete[-1] += receipt >> rank_bits
    pos = candidates[receipt % (1 << rank_bits)]
    anchor = (query >> t) ^ complete[pos]
    answer = tuple(((anchor ^ a) << t) | tag for a, tag in zip(complete, tags))
    assert answer == source and len(blob) == (reply_size + 7) // 8
    return True, blob, answer, reply_size


def ordered_test(w, d, start, stop, cap, adaptive):
    domain = range(1 << w)
    coverage = hits = total_bits = total_octets = above = multi = nsrc = 0
    depths = Counter()
    possible, screens = {}, {}
    for source in permutations(domain, d):
        code, t, missing = encode(source, w, start, stop, cap, adaptive)
        parsed = unpack_code(code, w, d, start, stop, cap, adaptive)
        assert parsed[0] == t
        nsrc += 1
        depths[str(t)] += 1
        mask = 0
        for q in domain:
            issued, blob, output, length = issue(q, source, parsed, missing)
            mask |= int(issued) << q
            coverage += issued
            assert output == (source if q in source else ())
            if blob is not None:
                hits += 1
                total_bits += length
                total_octets += len(blob)
                above += length > cap
                multi += len(blob) > 1
        possible[code] = possible.get(code, 0) | sum(1 << q for q in source)
        assert screens.setdefault(code, mask) == mask
    assert possible == screens
    counted = dict(sources=nsrc, source_query_pairs=nsrc * len(domain), possible_pairs=coverage,
                   positive_pairs=hits, positive_payload_bits=total_bits, positive_payload_bytes=total_octets,
                   positive_multibyte_pairs=multi, positive_over_budget=above, depth_sources=dict(depths))
    assert counted == totals(w, d, leaves(w, d, start, stop, cap, adaptive), cap)
    if not above:
        assert Fraction(coverage, nsrc * len(domain)) >= Fraction(d * perm(len(domain), d),
                                                                (1 << cap) * len(domain) ** d)
    return dict(word_bits=w, d=d, start=start, stop=stop, cap=cap, adaptive=adaptive,
                source_query_pairs=nsrc * len(domain), nonempty_sketch_cells=len(possible))


def direct_subset_test():
    # Occupancies ignore ordering, so these 4,368 subsets represent all 524,160 ordered sources.
    counts = Counter()
    for source in combinations(range(16), 5):
        t = direct_depth(source, 1, 2, 4, True)
        for q in range(16):
            counts["possible"] += any(q % (1 << t) == x % (1 << t) for x in source)
    result = totals(4, 5, leaves(4, 5, 1, 2, 4, True), 4)
    assert counts["possible"] * factorial(5) == result["possible_pairs"]
    return dict(unordered_sources=comb(16, 5), equivalent_ordered_sources=perm(16, 5))


def wide_tests():
    examples = [(0, 256, 1, 2, 3), (0, 256, 512, 768, 1024),
                (0, 1, 2, 3, 4), (0, 32, 64, 1, 2), (0, 64, 128, 1, 2)]
    seed = 840423
    rng = Random(seed)
    for _ in range(200):
        examples.append(tuple(rng.sample(range(1 << 52), 5)))
    depths, queries = set(), 0
    for source in examples:
        for name, (start, stop, adaptive) in MODES.items():
            packed, t, missing = encode(source, 52, start, stop, 8, adaptive)
            sketch = packed.to_bytes(26, "big")
            assert len(sketch) == 26
            parsed = unpack_code(int.from_bytes(sketch, "big"), 52, 5, start, stop, 8, adaptive)
            assert t == parsed[0]
            if adaptive:
                depths.add(t)
            for q in {*source, 128, 5, (1 << 52) - 1, source[0] ^ (1 << 25)}:
                _, blob, answer, _ = issue(q, source, parsed, missing)
                assert answer == (source if q in source else ())
                assert name == "Fixed8" or blob is None or len(blob) == 1
                queries += 1
    assert depths == {5, 6, 7, 8}
    pairs = {}
    for name in ("Adaptive", "Fixed8"):
        start, stop, adaptive = MODES[name]
        source = examples[0]
        packed, t, missing = encode(source, 52, start, stop, 8, adaptive)
        parsed = unpack_code(packed, 52, 5, start, stop, 8, adaptive)
        pairs[name] = {}
        for q in (0, 128):
            issued, blob, _, _ = issue(q, source, parsed, missing)
            pairs[name][str(q)] = dict(t=t, lookup=issued, payload_bytes=len(blob) if blob is not None else 0,
                                       row=blob is not None)
    assert pairs["Adaptive"]["0"]["payload_bytes"] == 1 and pairs["Fixed8"]["0"]["payload_bytes"] == 2
    assert pairs["Adaptive"]["128"]["lookup"] and not pairs["Fixed8"]["128"]["lookup"]
    # Show that Fixed8 actually needs more than 256 possible outputs at the same sketch and q,
    # rather than merely wasting one bit in the prescribed serialization.
    code = encode(examples[0], 52, 8, 8, 8, False)[0]
    parsed = unpack_code(code, 52, 5, 8, 8, 8, False)
    outputs = {}
    for anchor in (0, 1):
        for m in range(256):
            high = (anchor, anchor ^ 1, anchor, anchor, anchor ^ m)
            source = tuple((y << 8) | tag for y, tag in zip(high, (0, 0, 1, 2, 3)))
            assert encode(source, 52, 8, 8, 8, False) == (code, 8, m)
            _, payload, answer, _ = issue(0, source, parsed, m)
            assert payload not in outputs and answer == source
            outputs[payload] = answer
    assert len(set(outputs.values())) == 512
    return dict(seed=seed, sources=len(examples), queries=queries, cases=pairs,
                fixed8_distinct_replies_one_cell_one_q=len(outputs))


def compute():
    w, d = 52, 5
    n = 1 << w
    production = {}
    for name, (start, stop, adaptive) in MODES.items():
        counts = totals(w, d, leaves(w, d, start, stop, 8, adaptive), 8)
        m = metrics(w, d, counts)
        if not adaptive:
            exact = 1 - Fraction(perm(n - (n >> stop), d), perm(n, d))
            assert exact == m["coverage"]
        if name == "Fixed8":
            collision = 1 - Fraction(perm(n - (n >> 8), d - 1), perm(n - 1, d - 1))
            assert collision == m["multibyte_hit_probability"]
        else:
            assert m["positive_bytes"] == 1 and not counts["positive_over_budget"]
        m["coverage_minus_lower"] = m["coverage"] - m["lower_one_byte"]
        m["coverage_over_lower"] = m["coverage"] / m["lower_one_byte"]
        production[name] = dict(counts=counts, exact={k: str(v) for k, v in m.items()})
    tests = [ordered_test(*config) for config in
             ((3, 5, 1, 1, 4, False), (4, 3, 1, 1, 3, False), (4, 3, 2, 2, 3, False),
              (4, 3, 1, 2, 3, True))]
    return dict(production=production, ordered_checks=tests, subset_check=direct_subset_test(),
                wide_checks=wide_tests())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--out", type=Path)
    args = cli.parse_args()
    if not __debug__:
        cli.error("run without -O")
    results = compute()
    if args.verify:
        assert json.loads((HERE / "results.json").read_text(encoding="utf-8")) == results
    else:
        with args.out.open("x", encoding="utf-8", newline="\n") as file:
            json.dump(results, file, indent=2)
            file.write("\n")
    for name, value in results["production"].items():
        print(name, "coverage", float(Fraction(value["exact"]["coverage"])))
