"""Audit each query against joint exhaustive possible-world ranks, and check its actual mask."""
from collections import Counter, defaultdict
from fractions import Fraction
import random
import sys
from panel import HERE, legal, policies, prepare, reference, save, variable_targets, windows
from reach import Index, decide


def fraction_order(events, mask):
    scores, tags = defaultdict(Fraction), {}
    for i, (d, row) in enumerate(events):
        if mask & (1 << i):
            for j, p in enumerate(row):
                scores[p] += Fraction(1, d)
                tags[p] = (i, -j)
    return sorted(scores, key=lambda p: (scores[p], tags[p]), reverse=True)


def check_synthetic():
    # Keeping common support without fixing the target's latest occurrence can remove the only witness.
    order = [(2, ["q","p"]), (2, ["p","q"])]
    assert [fraction_order(order,m).index("p") + 1 for m in (1,3)] == [2,1]
    # The free group gives p and r equal increments, but moves r's tie past p's anchor.
    late = [(2, row.split()) for row in ("p u","q x","q y","q z","p r","r v")]
    assert [fraction_order(late,m).index("p") + 1 for m in (30,63)] == [2,3]
    assert "p" not in fraction_order([(1,["q"]),(1,["p"])], 1)
    rng = random.Random(73113)
    checked = queries = 0
    for _ in range(520):
        n = rng.randint(1, 8)
        names = list(range(rng.randint(2, 8)))
        rows = [rng.sample(names, rng.randint(1,len(names))) for i in range(n)]
        es = [(len(row) + rng.randrange(3), row) for row in rows]  # allow projected evidence
        labels = [rng.randrange(min(5,n)) for _ in es]
        gs = [sum(1 << i for i,t in enumerate(labels) if t == k) for k in sorted(set(labels))]
        fixed, free = gs[0], gs[1:]
        idx = Index(es, fixed, free)
        orders = {m: fraction_order(es, m) for m in legal(free,fixed)}
        seconds = {v[1] for v in orders.values() if len(v)>1}
        for p in idx.names:
            for method in ("forced","anchored","gray"):
                mask,_ = decide(idx, p, method)
                assert (mask is not None) == (p in seconds)
                assert mask is None or orders[mask][1] == p
            queries += 1
        checked += len(orders)
    return dict(graphs=520, masks=checked, targets=queries, methods=3, corner_cases=3)


def run(verify):
    totals = defaultdict(Counter)
    rows = []
    for window in windows():
        events = window["events"]
        prepared = prepare(events)
        for mode, fixed, free in policies(window):
            idx = Index(events, fixed, free)
            pinned, targets = variable_targets(events, fixed)
            allowed = legal(free, fixed)
            seconds = set()
            for mask in allowed:
                rank = reference(prepared,mask)
                if len(rank)>1:
                    seconds.add(rank[1])
            cases = []
            for p in sorted(targets):
                witness, counters = decide(idx,p,"forced")
                ok = witness is not None
                assert ok == (p in seconds), (window["session"], p, witness)
                assert not ok or (witness in allowed and reference(prepared,witness)[1] == p)
                totals[(window["run"],mode,"also_pinned" if p in pinned else "removable")].update(
                    dict(counters,queries=1,reachable=int(ok)))
                cases.append([p, int(p in pinned), witness, dict(counters)])
            rows.append(dict(run=window["run"],session=window["session"],task=window["task"],stop=window["stop"],
                             mode=mode, masks=len(allowed), targets=cases))
    summary = {"/".join(k): d for k,d in totals.items()}
    synthetic = check_synthetic()
    save(HERE/"audit-summary.json",dict(cells=summary,synthetic=synthetic,
         windows_by_policy=len(rows),masks=sum(r["masks"] for r in rows)),verify)
    save(HERE/"witnesses.json.gz",rows,verify)
    print("verified", sum(v["queries"] for v in totals.values()), "queries", synthetic)


if __name__ == "__main__":
    run("--verify" in sys.argv)
