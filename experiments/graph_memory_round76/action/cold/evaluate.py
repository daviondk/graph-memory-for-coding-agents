"""Grade the two-address cold cache on sealed action occurrences and bootstrap tasks jointly."""
import numpy as np
from forecast import HERE, EXTERNAL, FAMILIES, TOOLS, digest, read, store
from grade import rank, utility, METRICS

MODES = ("learned", "refill", "swap1", "decay")


def summarize(rows):
    by_task = sorted({r["id"] for r in rows})
    groups = np.array([by_task.index(r["id"]) for r in rows])
    sizes = np.bincount(groups)
    draws = np.random.default_rng(76019).integers(len(by_task), size=(20000, len(by_task)))
    denominator = sizes[draws].sum(axis=1)
    summary = {}
    for mode in MODES:
        summary[mode] = {m: sum(utility(r["ranks"][mode], m) for r in rows) /
                          (len(rows) if m == "mrr3" else 1) for m in METRICS}
    pairs = {}
    for subject, control, label in [("learned", m, m) for m in MODES[1:]] + [("refill", "decay", "refill_vs_decay")]:
        pairs[label] = {}
        for m in METRICS:
            d = np.array([utility(r["ranks"][subject], m) - utility(r["ranks"][control], m)
                          for r in rows])
            totals = np.bincount(groups, weights=d)
            samples = totals[draws].sum(axis=1) / denominator
            pairs[label][m] = dict(delta=float(d.mean()), macro_delta=float((totals / sizes).mean()),
                                     ci95=np.quantile(samples, [.025, .975]).tolist(),
                                     wins=int((d > 0).sum()), losses=int((d < 0).sum()),
                                     issues_with_wins=len(set(groups[d > 0])),
                                     issues_with_losses=len(set(groups[d < 0])))
    return dict(n=len(rows), tasks=len(by_task), rank_metrics=summary, pairs=pairs,
                hot_pool_hits=sum(r["in_hot"] for r in rows),
                additional_cache_hits=sum(r["in_cold"] for r in rows),
                additional_candidate_exposures=sum(r["cold_size"] for r in rows),
                nonempty_cache=sum(bool(r["cold_size"]) for r in rows),
                changed_vs_decay={m: sum(r["changed"][m] for r in rows) for m in MODES[:-1]},
                changed_vs_refill=sum(r["changed_refill"] for r in rows))


def main():
    seal = read(HERE / "prediction-seal.json")
    assert all(digest(HERE / k) == v for k, v in seal["local"].items())
    assert all(digest(HERE.parent / k) == v for k, v in seal["upstream"].items())
    old_seal = read(HERE.parent / "prediction-seal.json")
    assert all(digest(HERE.parent.parents[1] / k) == v for k, v in old_seal["inputs"].items())
    old = read(HERE.parent / "per-action.json.gz")
    forecasts = read(HERE / "forecasts.json.gz")
    ref = read(EXTERNAL / "predictions.json.gz")
    labels = read(EXTERNAL / "actions.json.gz")
    detail = {}
    summary = {}
    for family in FAMILIES:
        pred = {(q, j, i): rest for q, j, i, *rest in forecasts[family]}
        issued = {(r["id"], r["section"], r["node"]): r for r in ref[family]}
        gold = {}
        for q, ys in labels[family].items():
            gold[q] = ({(0, int(i)): (tool, p) for i, (tool, p) in ys.items()} if family == "moatless"
                       else {(j, i): (tool, p) for j, i, tool, p in ys})
        rows = []
        for r in old[family]:
            key = (r["id"], r["section"], r["node"])
            tool, target = gold[key[0]][key[1:]]
            orig = issued[key]
            hot = orig["orders"][tool]["decay"]
            cold, read_list, edit_list, refill, swap1 = pred[key]
            learned = read_list if tool == "read" else edit_list
            lists = dict(learned=learned, refill=refill, swap1=swap1, decay=hot)
            for items in lists.values():
                assert set(items) <= set(orig["pool"]) | set(cold)
                assert items[:len(hot[:2])] == hot[:2]
            assert not set(cold) & set(orig["pool"])
            assert rank(hot, target) == r["ranks"]["decay"] and tool == r["kind"]
            rows.append(dict(id=key[0], section=key[1], node=key[2], kind=tool,
                             in_hot=r["in_pool"], in_cold=target in cold, cold_size=len(cold),
                             ranks={m: rank(ls, target) for m, ls in lists.items()},
                             changed={m: lists[m] != hot for m in MODES[:-1]},
                             changed_refill=learned != refill))
        detail[family] = rows
        summary[family] = summarize(rows)
    store(HERE / "per-action.json.gz", detail)
    store(HERE / "results.json", summary)
    for f, s in summary.items():
        print(f, {k: v for k, v in s.items() if k != "pairs"}, s["pairs"]["decay"]["hit3"])


if __name__ == "__main__":
    main()
