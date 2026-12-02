"""Independent event replay checks and descriptive accounting of rankable cases."""
from fractions import Fraction
from predict import encode, advance, traverse, read, HERE, EXTERNAL, FAMILIES, store


def slow_features(hist):
    seen = list(dict.fromkeys(p for _, files in reversed(hist) for p in files))
    feats, score = {}, {}
    for p in seen:
        events = [(age, typ, files) for age, (typ, files) in enumerate(reversed(hist)) if p in files]
        age, typ, files = events[0]
        feats[p] = (sum(age >= split for split in (1, 2, 4)), min(2, files.index(p)),
                    int(len(events) > 1), typ)
        score[p] = (sum(Fraction(1, (2**a) * len(fs)) for a, _, fs in events),
                    sum(Fraction(1, len(fs)) for _, _, fs in events))
    return sorted(seen, key=score.get, reverse=True), feats


def causal_test():
    sample = dict(nodes=[dict(id=0, parent=None, fs=[10, 11]),
                         dict(id=1, parent=0, fs=[11]), dict(id=2, parent=0, fs=[]),
                         dict(id=3, parent=1, fs=[]), dict(id=4, parent=2, fs=[])])
    def replay(feedback):
        out = {}
        traverse("moatless", sample, feedback, lambda _, i, hist: out.update({i: hist}))
        return out
    a = replay({"0": ["read", 11], "1": ["edit", 19]})
    b = replay({"0": ["read", 11], "1": ["read", 25]})
    assert a[0] == () and a[1] == a[2] == (("search", (10, 11)), ("read", (11,)))
    assert {i for i in a if a[i] != b[i]} == {3}
    assert a[4] == a[2] and a[3][-1] == ("edit", (19,))
    hist = ()
    for i in range(10):
        hist = advance(hist, [10, 20], ("read", i))
    assert len(hist) == 8 and encode(hist) == slow_features(hist)


def main():
    causal_test()
    sources, fb = read(EXTERNAL / "sources.json.gz"), read(EXTERNAL / "actions.json.gz")
    actions = read(HERE / "per-action.json.gz")
    out = {}
    for family in FAMILIES:
        seen = set()
        def verify(_, __, hist):
            if hist in seen:
                return
            assert encode(hist) == slow_features(hist)
            seen.add(hist)
        # These checks depend on anonymous numeric event IDs only.
        for s in sources[family]:
            traverse(family, s, fb[family][s["id"]], verify)
        rows = actions[family]
        movable = [r for r in rows if r["in_pool"] and r["n_pool"] > 3]
        misses = [r for r in rows if not r["ranks"]["decay"]]
        out[family] = dict(distinct_numeric_histories_checked=len(seen),
                           pool_above_three=sum(r["n_pool"] > 3 for r in rows),
                           target_in_pool_above_three=len(movable),
                           typed_hits_in_movable=sum(r["ranks"]["incidence"] != 0 for r in movable),
                           decay_hits_in_movable=sum(r["ranks"]["decay"] != 0 for r in movable),
                           decay_misses=len(misses), outside_pool=sum(not r["in_pool"] for r in misses),
                           reachable_misses=sum(r["in_pool"] for r in misses))
    store(HERE / "audit.json", out)
    print(out)


if __name__ == "__main__":
    main()
