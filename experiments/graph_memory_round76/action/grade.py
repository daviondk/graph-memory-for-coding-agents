"""Grade sealed predictions on the same recorded, deduplicated action panel as R73."""
from collections import Counter
import numpy as np
from predict import digest, EXTERNAL, FAMILIES, HERE, read, store, TOOLS

PRIMARY = "incidence"
CONTROLS = ("decay", "untyped", "world", "promoted", "typed", "lru")
METRICS = ("hit1", "hit3", "mrr3")


def rank(order, target):
    assert len(order) <= 3 and len(set(order)) == len(order)
    return order.index(target) + 1 if target in order else 0


def utility(r, metric):
    if metric == "hit1":
        return int(r == 1)
    if metric == "hit3":
        return int(r != 0)
    return 1.0 / r if r else 0.0


def measure(rows):
    assert rows
    return dict(n=len(rows), tasks=len({r["id"] for r in rows}),
                pool_hits=sum(r["in_pool"] for r in rows),
                candidate_exposures=sum(r["n_pool"] for r in rows),
                ranks={m: {metric: (sum(utility(r["ranks"][m], metric) for r in rows) /
                                     (len(rows) if metric == "mrr3" else 1))
                           for metric in METRICS} for m in (PRIMARY, *CONTROLS)})


def contrasts(rows):
    ids = sorted({r["id"] for r in rows})
    groups = np.array([ids.index(r["id"]) for r in rows])
    sizes = np.bincount(groups)
    draws = np.random.default_rng(76019).integers(len(ids), size=(20000, len(ids)))
    denom = sizes[draws].sum(axis=1)
    out = {}
    for control in CONTROLS:
        out[control] = {}
        for metric in METRICS:
            diff = np.array([utility(r["ranks"][PRIMARY], metric) -
                             utility(r["ranks"][control], metric) for r in rows])
            totals = np.bincount(groups, weights=diff)
            boots = totals[draws].sum(axis=1) / denom
            out[control][metric] = dict(delta=float(diff.mean()),
                                        ci95=np.quantile(boots, [.025, .975]).tolist(),
                                        macro_delta=float(np.mean(totals / sizes)),
                                        wins=int(sum(diff > 0)), losses=int(sum(diff < 0)),
                                        ties=int(sum(diff == 0)))
    return out


def evaluate():
    sig = read(HERE / "prediction-seal.json")
    assert all(digest(HERE / name) == wanted for name, wanted in sig["outputs"].items())
    assert all(digest(HERE.parents[1] / name) == wanted for name, wanted in sig["inputs"].items())
    forecasts = read(HERE / "forecasts.json.gz")
    controls = read(EXTERNAL / "predictions.json.gz")
    feedback = read(EXTERNAL / "actions.json.gz")
    reference = read(EXTERNAL / "per-action.json.gz")
    roster = read(EXTERNAL / "roster.json.gz")
    detail = {}
    summary = {}
    for family in FAMILIES:
        emitted = {(q, j, i): typed for q, j, i, *typed in forecasts[family]}
        labels = {}
        for q, lab in feedback[family].items():
            labels[q] = ({(0, int(i)): (k, p) for i, (k, p) in lab.items()} if family == "moatless"
                         else {(j, i): (k, p) for j, i, k, p in lab})
        seen = {}
        rows = []
        realized = set()
        for r in controls[family]:
            q, j, i = r["id"], r["section"], r["node"]
            if (j, i) not in labels[q]:
                continue
            realized.add((q, j, i))
            chain_key = (q, "chain", *r["chain"]) if r["chain"] else (q, "unique", j, i)
            tool, target = labels[q][j, i]
            if chain_key in seen:
                # The same action can be projected into more than one aligned section.
                assert seen[chain_key] == (tool, target)
                continue
            seen[chain_key] = (tool, target)
            order, stripped = emitted[q, j, i][TOOLS.index(tool)]
            allowed = set(r["pool"])
            assert set(order) <= allowed and set(stripped) <= allowed
            ranks = {PRIMARY: rank(order, target), "untyped": rank(stripped, target)}
            ranks.update({m: rank(r["orders"][tool][m], target) for m in CONTROLS if m != "untyped"})
            rows.append(dict(id=q, section=j, node=i, kind=tool, in_pool=target in allowed,
                             n_pool=len(allowed), h=r["h"], ranks=ranks))
        assert realized == {(q, j, i) for q, ys in labels.items() for j, i in ys}
        assert len(rows) == len(reference[family])
        for r, old in zip(rows, reference[family], strict=True):
            for k in ("id", "section", "node", "n_pool", "in_pool", "kind", "h"):
                assert r[k] == old[k]
            assert all(r["ranks"][m] == old["ranks"][m] for m in CONTROLS if m != "untyped")
        groups = {tool: [r for r in rows if r["kind"] == tool] for tool in TOOLS}
        summary[family] = dict(selected_tasks=len(roster["rows"][family]),
                               issued_prefixes=len(emitted), appearances=len(realized),
                               overall=measure(rows), by_tool={k: measure(v) for k, v in groups.items()},
                               paired=contrasts(rows), pool_size_hist=dict(Counter(r["n_pool"] for r in rows)))
        detail[family] = rows
    store(HERE / "per-action.json.gz", detail)
    store(HERE / "results.json", summary)
    for family, info in summary.items():
        print(family, info["overall"], "paired decay", info["paired"]["decay"])


if __name__ == "__main__":
    evaluate()
