"""Post-hoc oracle coverage at increasing ancestor-only horizons. No ranking is evaluated."""
from collections import Counter, defaultdict
from predict import read, store, HERE, EXTERNAL, FAMILIES

BOUNDS = (8, 16, 32)


def append(history, files, action):
    after = history
    if files:
        after += (tuple(files),)
    if action:
        after += ((action[1],),)
    return after


def replay(family, src, ys, inspect):
    if family == "moatless":
        children = defaultdict(list)
        for n in src["nodes"]:
            children[n["parent"]].append(n)
        def walk(parent, history):
            for n in children[parent]:
                y = ys.get(str(n["id"]))
                inspect(0, n["id"], history, y)
                walk(n["id"], append(history, n["fs"], y))
        walk(None, ())
    else:
        labels = {(j, i): (k, p) for j, i, k, p in ys}
        for j, sec in enumerate(src["sections"]):
            if not sec["align"]:
                continue
            nodes = {n["id"]: n for n in sec["nodes"]}
            hist = ()
            for pos, i in enumerate(sec["first"]):
                n = nodes[i]
                assert n["fully_observed"]
                y = labels.get((j, i))
                if pos:
                    assert n["parent"] == sec["first"][pos - 1]
                    inspect(j, i, hist, y)
                hist = append(hist, n["fs"], y)


def main():
    detail = read(HERE / "per-action.json.gz")
    sources = read(EXTERNAL / "sources.json.gz")
    labels = read(EXTERNAL / "actions.json.gz")
    out = {}
    for family in FAMILIES:
        gold = {(r["id"], r["section"], r["node"]): r for r in detail[family]}
        stats = {str(b): Counter() for b in (*BOUNDS, "all")}
        gaps = []
        covered = set()
        for src in sources[family]:
            q = src["id"]
            def inspect(j, i, hist, y):
                key = (q, j, i)
                if key not in gold:
                    return
                covered.add(key)
                assert y and y[0] == gold[key]["kind"]
                target = y[1]
                for b in (*BOUNDS, "all"):
                    window = hist if b == "all" else hist[-b:]
                    pool = {p for files in window for p in files}
                    stats[str(b)]["oracle_hits"] += target in pool
                    stats[str(b)]["candidates_offered"] += len(pool)
                    if b == 8:
                        assert (target in pool) == gold[key]["in_pool"]
                        assert len(pool) == gold[key]["n_pool"]
                for lag, event in enumerate(reversed(hist), 1):
                    if target in event:
                        gaps.append(lag)
                        break
            replay(family, src, labels[family][q], inspect)
        assert covered == set(gold)
        out[family] = dict(actions=len(gold), horizons=stats, first_observed_in_action=len(gold) - len(gaps),
                           last_seen_lag_hist=dict(Counter(gaps)))
    store(HERE / "coverage.json", out)
    for f, v in out.items():
        print(f, v["horizons"], "new to observed history", v["first_observed_in_action"])


if __name__ == "__main__":
    main()
