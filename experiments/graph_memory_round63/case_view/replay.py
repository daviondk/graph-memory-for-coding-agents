"""Retract a past commit from a fixed observation window, rerank, then grade."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"path_control"))
from rank import build_row, read, write


def predict(rows, original):
    results = {}
    for q, x in rows.items():
        shas = sorted({rev for slots in x["events"] for rev, _, _ in slots})
        full = original[q]["path_history"]
        assert full == build_row(q, x)[0]["path_history"]
        changed = {}
        for rev in shas + ["all"]:
            events = [[e for e in slots if rev != "all" and e[0] != rev] for slots in x["events"]]
            ranks, _ = build_row(q, dict(paths=x["paths"], anchors=x["anchors"], events=events))
            changed[rev] = ranks["path_history"]
        assert changed["all"] == original[q]["path"]
        results[q] = changed
    return results


def grade(rows, original, changes, labels):
    totals = Counter(queries=len(rows), exact_path_control=len(rows))
    examples = []
    for q, variants in changes.items():
        truth = set(labels[q]["inside"])
        def hits(order):
            return len(truth.intersection(order[:5]))
        full = original[q]["path_history"]
        base5, full5 = hits(variants["all"]), hits(full)
        if len(variants) > 1:
            totals["queries_with_commits"] += 1
        moves = []
        changed_set = False
        for rev, order in variants.items():
            if rev == "all":
                continue
            delta = hits(order) - full5
            totals["individual_retractions"] += 1
            if set(full[:5]) != set(order[:5]):
                changed_set = True
                totals["changed_top5_sets"] += 1
            totals["recall_up" if delta>0 else "recall_down" if delta<0 else "recall_tied"] += 1
            moves.append(delta)
        totals["queries_with_changed_set"] += changed_set
        totals["queries_with_changed_recall"] += any(moves)
        if full5 > base5:
            totals["benefiting_queries"] += 1
            lost = min(moves, default=0) < 0
            totals["benefits_reduced_by_any_one"] += lost
            totals["benefits_erased_by_any_one"] += full5 + min(moves, default=0) <= base5
            totals["benefits_preserved_against_every_one"] += not lost
            examples.append(dict(id=q, repo=rows[q]["repo"], full_hits=full5,
                                 base_hits=base5, gold_size=labels[q]["gold_size"], deltas=moves))
    return dict(counts=dict(totals), benefiting_cases=examples)


def portable(rows, original, changes, labels):
    result = {}
    for q, x in rows.items():
        result[q] = dict(repo=x["repo"], base=x["base"], kind=x["kind"], anchors=x["anchors"],
                         paths=x["paths"], events=x["events"], native=original[q]["native"],
                         full=original[q]["path_history"], after=changes[q],
                         gold=labels[q]["inside"], denominator=labels[q]["gold_size"])
    data = json.dumps(result, ensure_ascii=True, separators=(",",":")).replace("<","\\u003c")
    html = (HERE/"template.html").read_text(encoding="utf-8").replace("##CASE_DATA##",data).encode()
    buffer = BytesIO()
    with zipfile.ZipFile(buffer,"w") as archive:
        spec = zipfile.ZipInfo("graph-evidence.html", date_time=(1980,1,1,0,0,0))
        spec.create_system = 3
        spec.external_attr = 0o100644 << 16
        spec.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(spec, html)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    rows = read(HERE.parent/"dense_transfer"/"inputs.json.gz")
    original = read(HERE.parent/"path_control"/"ranks.json.gz")
    changes = predict(rows, original)
    labels = read(HERE.parent/"dense_transfer"/"labels.json.gz")["observations"]
    summary = grade(rows, original, changes, labels)
    for name,value in (("orders.json.gz",changes),("results.json",summary)):
        path = HERE/name
        if args.verify:
            assert read(path)==value
        else:
            write(path,value)
    data = portable(rows, original, changes, labels)
    bundle = HERE/"graph-evidence.zip"
    if args.verify:
        assert data == bundle.read_bytes()
    else:
        bundle.write_bytes(data)
    print(summary["counts"], "ZIP SHA256", sha256(data).hexdigest())


if __name__=="__main__":
    main()
