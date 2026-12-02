"""Fixed-budget streaming evictions and a categorical model of the final recommendation slot."""
from collections import Counter, defaultdict
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from predict import digest, encode, EXTERNAL, FAMILIES, read, store, TOOLS, TRAIN

START = ((), ())


def insert(state, kind, files):
    hot, cold = state
    stream = hot + ((kind, tuple(files)),)
    hot = stream[-8:]
    live = {p for _, fs in hot for p in fs}
    evicted = []
    if len(stream) > 8:
        old_kind, old_files = stream[0]
        evicted = [(p, old_kind) for p in old_files if p not in live]
    # The evicted event was live before update and therefore disjoint from the previous cold slots.
    new_cold = tuple((evicted + [(p, k) for p, k in cold if p not in live])[:2])
    assert len({p for p, _ in new_cold}) == len(new_cold)
    assert all(p not in live for p, _ in new_cold)
    return hot, new_cold


def advance(state, search, feedback):
    if search:
        state = insert(state, "search", search)
    if feedback:
        kind, file = feedback
        state = insert(state, kind, [file])
    return state


def visit(family, src, ys, emit):
    if family == "moatless":
        children = defaultdict(list)
        for n in src["nodes"]:
            children[n["parent"]].append(n)
        def walk(parent, s):
            for n in children[parent]:
                i = n["id"]
                emit(0, i, s)
                walk(i, advance(s, n["fs"], ys.get(str(i))))
        walk(None, START)
    else:
        labels = {(j, i): (kind, p) for j, i, kind, p in ys}
        for j, sec in enumerate(src["sections"]):
            if not sec["align"]:
                continue
            nodes = {n["id"]: n for n in sec["nodes"]}
            s = START
            for pos, i in enumerate(sec["first"]):
                n = nodes[i]
                assert n["fully_observed"]
                if pos:
                    assert n["parent"] == sec["first"][pos - 1]
                    emit(j, i, s)
                s = advance(s, n["fs"], labels.get((j, i)))


def options(state):
    hot, cold = state
    ordered, features = encode(hot)
    clipped = ordered[:3]
    options = []
    if len(clipped) == 3:
        p = clipped[-1]
        options.append((p, "hot3", features[p][-1]))
    for pos, (p, k) in enumerate(cold, 1):
        options.append((p, f"cold{pos}", k))
    return clipped, options


def keys(role, tool, origin, n):
    return ((role,), (role, tool), (role, tool, origin), (role, tool, origin, n))


def fit(allowed):
    good, total = Counter(), Counter()
    seen = set()
    for data, labels in TRAIN:
        ys = read(labels)
        for src in read(data):
            q = src["id"]
            if q not in allowed:
                continue
            assert q not in seen
            seen.add(q)
            def learn(_, i, state):
                label = ys[q].get(str(i))
                if not label:
                    return
                tool, target = label
                hot, choices = options(state)
                for p, role, origin in choices:
                    for cell in ((), *keys(role, tool, origin, len(hot))):
                        total[cell] += 1
                        good[cell] += p == target
            visit("moatless", src, ys[q], learn)
    assert seen == allowed
    return {k: (good[k], n) for k, n in total.items()}


def build_ranker(model):
    h, n = model[()]
    base = Fraction(h + 1, n + 2)
    @lru_cache(maxsize=256)
    def score(role, tool, origin, depth):
        prob = base
        for key in keys(role, tool, origin, depth):
            h, n = model.get(key, (0, 0))
            prob = (h + 8 * prob) / (n + 8)
        return prob

    def recommend(tool, hot, choices):
        ordered = sorted(choices, key=lambda x: score(x[1], tool, x[2], len(hot)), reverse=True)
        return (hot[:2] + [p for p, _, _ in ordered])[:3]
    return recommend


def main():
    allowed = set(read(HERE.parent / "model.json")["training_issues"])
    roster = read(EXTERNAL / "roster.json.gz")
    assert allowed.isdisjoint({r["id"] for rows in roster["rows"].values() for r in rows})
    table = fit(allowed)
    rank = build_ranker(table)
    store(HERE / "model.json", [[list(k), h, n] for k, (h, n) in sorted(table.items())])
    sources, labels, ref = [read(EXTERNAL / (f + ".json.gz")) for f in ("sources", "actions", "predictions")]
    out = {}
    for family in FAMILIES:
        baseline = {(r["id"], r["section"], r["node"]): r for r in ref[family]}
        rows = []
        for src in sources[family]:
            q = src["id"]
            def forecast(j, i, state):
                hot, choices = options(state)
                r = baseline[q, j, i]
                assert r["orders"]["read"]["decay"] == hot == r["orders"]["edit"]["decay"]
                cold = [p for p, _ in state[1]]
                assert set(cold).isdisjoint(r["pool"])
                learned = [rank(t, hot, choices) for t in TOOLS]
                refill = (hot + cold)[:3]
                swap = (hot[:2] + cold[:1] + hot[2:] + cold[1:])[:3]
                rows.append([q, j, i, cold, *learned, refill, swap])
            visit(family, src, labels[family][q], forecast)
        assert len(rows) == len(baseline) and len({tuple(row[:3]) for row in rows}) == len(rows)
        out[family] = rows
    store(HERE / "forecasts.json.gz", out)
    upstream = {name: digest(HERE.parent / name) for name in ("predict.py", "model.json", "prediction-seal.json")}
    seal = {p: digest(HERE / p) for p in ("PROTOCOL_RU.md", "model.json", "forecast.py", "forecasts.json.gz")}
    store(HERE / "prediction-seal.json", dict(local=seal, upstream=upstream))
    print("cells", len(table), "prefixes", {f: len(rows) for f, rows in out.items()})


if __name__ == "__main__":
    main()
