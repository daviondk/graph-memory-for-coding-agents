"""Replay the source-admission experiment on four sealed R84 panels."""
import argparse
from collections import Counter
import gzip
import hashlib
import json

import numpy as np

from cache import Cache, HERE, MODES, R84
from routes import Client, compact, inputs
from server import Server

BUDGETS = (32, 128, 512)
PRIMARY = 128
PLANS = [("None", 0)] + [(mode, size) for size in BUDGETS for mode in MODES[1:]]


def field(values, key):
    return values.get(key, 0)


def replay(records, plans=PLANS):
    server = Server("PlusByte")
    writer = Client("PlusByte")
    caches = {(m, n): Cache(m, n) for m, n in plans}
    originals = []
    digest = hashlib.sha256()
    total_answers = 0
    try:
        for i, (words, queries) in enumerate(records):
            words = tuple(words)
            originals.append(words)
            bodies = writer.write(words, replies=True)
            server.write(i, words, bodies)
            for cache in caches.values():
                cache.write(words)
            for step, q in queries:
                oracle = [(k, row) for k, row in enumerate(originals) if q in row]
                digest.update(compact([step, q, oracle]) + b"\n")
                total_answers += len(oracle)
                for cache in caches.values():
                    assert cache.read(q, server) == oracle, (step, cache.mode, cache.budget)
        assert server.finish().get("selects", 0) == sum(c.metrics["sql"] for c in caches.values())
    finally:
        server.db.close()
    stats = {}
    for (mode, size), cache in caches.items():
        m = cache.metrics
        m["exchange"] = 16*m["sql"] + 8*m["rows"] + m["blob"]
        stats[f"{mode}/{size}"] = dict(m)
    return dict(answer_rows=total_answers, ordered_sha256=digest.hexdigest(), plans=stats)


def paired(tasks, method, control):
    values = np.asarray([(field(t["plans"][method], "exchange")-field(t["plans"][control], "exchange"))
                         /t["plans"][method]["reads"] for t in tasks])
    projects = sorted({t["project"] for t in tasks})
    ids = [projects.index(t["project"]) for t in tasks]
    sampled = np.random.default_rng(850701).integers(len(projects), size=(10000, len(projects)))
    diffs = np.bincount(ids, weights=values)[sampled].sum(axis=1)/np.bincount(ids)[sampled].sum(axis=1)
    return dict(mean=float(values.mean()), ci=np.quantile(diffs, [.025, .975]).tolist(),
                lower=int(sum(values < 0)), same=int(sum(values == 0)), higher=int(sum(values > 0)))


def analyze(ledger):
    output = {}
    for panel in sorted({k.split("/")[0] for k in ledger}):
        rows = [r for k, r in sorted(ledger.items()) if k.startswith(panel + "/")]
        active = [r for r in rows if r["plans"]["None/0"].get("reads", 0)]
        names = rows[0]["plans"].keys()
        totals = {}
        for plan in names:
            counts = sum((Counter(r["plans"][plan]) for r in rows), Counter())
            counts["peak_extra"] = max(field(r["plans"][plan], "peak_extra") for r in rows)
            totals[plan] = dict(counts)
        contrasts = {"Anchor/"+str(b):{control: paired(active, "Anchor/"+str(b), control)
                     for control in ["None/0"] + [m+"/"+str(b) for m in MODES[1:-1]]} for b in BUDGETS}
        output[panel] = dict(tasks=len(active), projects=len({r["project"] for r in active}),
                             answers=sum(r["answer_rows"] for r in rows), totals=totals, contrasts=contrasts)
    return output


def synthetic():
    a = tuple(31+i*131071 for i in range(7))
    b = (a[2], 53, 89, 107, 967)
    c = (193, 221, 631, 269, 709)
    rows = [(a, [(10, a[2]), (11, a[4]), (12, 0)]), (b, [(17, a[2]), (18, 89), (19, 0)]),
            (c, [(26, a[2]), (27, 269), (28, 269), (29, 0)])]
    states = replay(rows, [(m, bgt) for m in MODES for bgt in (0, 16, 24, 128)])
    plain = states["plans"]["None/0"]
    for m in MODES:
        baseline = states["plans"][m+"/0"]
        assert [field(baseline, k) for k in ("sql", "rows", "blob")] == [field(plain, k) for k in ("sql", "rows", "blob")]
    assert states["plans"]["QueryMemo/128"]["invalidations"] >= 1
    assert states["plans"]["Anchor/128"]["anchors_tested_on_write"] >= 1
    assert states["plans"]["Read/24"]["evictions"] >= 1
    assert states["plans"]["Write/128"].get("sql", 0) == 0


def load(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)


def save(path, values, verify):
    if verify:
        assert values == load(path), path
        return
    body = compact(values) + b"\n"
    if path.suffix == ".gz":
        body = gzip.compress(body, mtime=0)
    with path.open("xb") as file:
        file.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    synthetic()
    ledger = {}
    for panel, sid, task, project, records in inputs():
        data = replay(records)
        data.update(task=task, project=project)
        ledger[panel + "/" + sid] = data
    summary = analyze(ledger)
    old = load(R84 / "general" / "results.json.gz")
    for panel, result in summary.items():
        current = result["totals"]["None/0"]
        base = old[panel]["modes"]["PlusByte"]["metrics"]
        assert [current[a] for a in ("sql", "rows", "blob", "exchange", "reads")] == [
            base[b] for b in ("sql", "rows", "blob_bytes", "modeled_bytes", "reads")]
        assert result["answers"] == old[panel]["demand"]["answer_rows"]
    save(HERE/"ledger.json.gz", ledger, args.verify)
    save(HERE/"results.json", summary, args.verify)
    print("Verified", len(ledger), "sessions, literal ordered answers and matched R84 baseline.")
    print(summary["Cursor3"]["contrasts"]["Anchor/128"]["Both/128"])


if __name__ == "__main__":
    main()
