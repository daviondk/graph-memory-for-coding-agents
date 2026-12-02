"""Fit anonymous candidate frequencies and emit both tools' ranked choices at every prefix."""
from collections import Counter, defaultdict
from fractions import Fraction
from functools import lru_cache
import gzip
from hashlib import sha256
import json
from math import lcm
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "graph_memory_round72"
EXTERNAL = HERE.parents[1] / "graph_memory_round73" / "robust_external"
FAMILIES = ("moatless", "codestory")
TOOLS = ("read", "edit")
TRAIN = [
    (OLD / "actions/observations.json.gz", OLD / "actions/closed-labels.json.gz"),
    (OLD / "registers/sources.json.gz", OLD / "registers/observed-actions.json.gz"),
]


def read(path):
    data = path.read_bytes()
    if path.suffix == ".gz":
        data = gzip.decompress(data)
    return json.loads(data)


def store(path, obj):
    data = (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode()
    if path.suffix == ".gz":
        data = gzip.compress(data, mtime=0)
    if "--verify" in sys.argv:
        assert data == path.read_bytes(), path
    else:
        path.write_bytes(data)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def advance(hist, search, feedback):
    if search:
        assert len(set(search)) == len(search)
        hist = (*hist, ("search", tuple(search)))[-8:]
    if feedback:
        kind, file = feedback
        assert kind in TOOLS
        hist = (*hist, (kind, (file,)))[-8:]
    return hist


def traverse(family, src, feedback, emit):
    """Emit receives no current observation or label. Only completed ancestors update the child."""
    if family == "moatless":
        children = defaultdict(list)
        for node in src["nodes"]:
            children[node["parent"]].append(node)

        def visit(parent, hist):
            for node in children[parent]:
                i = node["id"]
                emit(0, i, hist)
                visit(i, advance(hist, node["fs"], feedback.get(str(i))))

        visit(None, ())
    else:
        actions = {(j, i): (k, p) for j, i, k, p in feedback}
        for j, section in enumerate(src["sections"]):
            if not section["align"]:
                continue
            nodes = {n["id"]: n for n in section["nodes"]}
            hist = ()
            for pos, i in enumerate(section["first"]):
                n = nodes[i]
                assert n["fully_observed"]
                if pos:
                    assert section["first"][pos - 1] == n["parent"]
                    emit(j, i, hist)
                hist = advance(hist, n["fs"], actions.get((j, i)))


def encode(hist):
    unit = lcm(*(len(files) for _, files in hist))
    total, decay, count = Counter(), Counter(), Counter()
    latest = {}
    for i, (kind, files) in enumerate(hist):
        weight = unit // len(files)
        for pos, file in enumerate(files):
            total[file] += weight
            decay[file] += (1 << i) * weight
            count[file] += 1
            latest[file] = (i, -pos)
    order = sorted(latest, key=lambda p: (decay[p], total[p], latest[p]), reverse=True)
    features = {}
    for p in order:
        i, negpos = latest[p]
        age = len(hist) - 1 - i
        age_bin = age if age < 2 else (2 if age < 4 else 3)
        features[p] = (age_bin, min(-negpos, 2), int(count[p] > 1), hist[i][0])
    return order, features


def levels(kind, features):
    age, pos, repeated, origin = features
    return ((kind,), (kind, age), (kind, age, pos, repeated), (kind, age, pos, repeated, origin))


def fit(excluded):
    hits, exposures = Counter(), Counter()
    stats = Counter()
    train_ids = []
    for srcpath, fbpath in TRAIN:
        feedback = read(fbpath)
        for s in read(srcpath):
            q = s["id"]
            if q in excluded:
                stats["excluded"] += 1
                continue
            assert q not in train_ids
            train_ids.append(q)
            ys = feedback[q]
            def learn(_, i, hist):
                label = ys.get(str(i))
                if not label:
                    return
                kind, target = label
                assert kind in TOOLS
                stats["actions"] += 1
                stats["actions_" + kind] += 1
                _, features = encode(hist)
                stats["target_in_pool"] += target in features
                for file, values in features.items():
                    for group in ((), *levels(kind, values)):
                        exposures[group] += 1
                        hits[group] += file == target
            traverse("moatless", s, ys, learn)
    assert train_ids and not set(train_ids) & excluded
    return {k: (hits[k], n) for k, n in exposures.items()}, sorted(train_ids), dict(stats)


def make_ranker(table):
    h, n = table[()]
    root = Fraction(h + 1, n + 2)

    @lru_cache(maxsize=1024)
    def estimates(kind, values):
        value = root
        result = []
        for key in levels(kind, values):
            h, n = table.get(key, (0, 0))
            value = (h + 8 * value) / (n + 8)
            result.append(value)
        return result[-1], result[-2]

    def predict(hist):
        decay, feats = encode(hist)
        ranks = {}
        for kind in TOOLS:
            scores = {p: estimates(kind, feats[p]) for p in decay}
            ranks[kind] = [
                sorted(decay, key=lambda p: scores[p][idx], reverse=True)[:3]
                for idx in (0, 1)
            ]
        return decay, ranks

    return predict


def main():
    roster = read(EXTERNAL / "roster.json.gz")
    excluded = {item["id"] for rows in roster["rows"].values() for item in rows}
    table, train_ids, stats = fit(excluded)
    params = [[list(k), h, n] for k, (h, n) in sorted(table.items())]
    store(HERE / "model.json", dict(training_issues=train_ids, training=stats, cells=params))
    rank = make_ranker(table)
    src, labels = read(EXTERNAL / "sources.json.gz"), read(EXTERNAL / "actions.json.gz")
    # Reference archive has predictions at every prefix and no current action labels.
    ref = read(EXTERNAL / "predictions.json.gz")
    out = {}
    for family in FAMILIES:
        by_key = {(r["id"], r["section"], r["node"]): r for r in ref[family]}
        rows = []
        used = set()
        for s in src[family]:
            q = s["id"]
            def forecast(j, i, hist):
                k = (q, j, i)
                assert k not in used
                used.add(k)
                decay, ranks = rank(hist)
                r = by_key[k]
                assert len(hist) == r["h"] and set(decay) == set(r["pool"])
                assert decay[:3] == r["orders"]["read"]["decay"] == r["orders"]["edit"]["decay"]
                rows.append([q, j, i, ranks["read"], ranks["edit"]])
            traverse(family, s, labels[family][q], forecast)
        assert used == set(by_key)
        out[family] = rows
    store(HERE / "forecasts.json.gz", out)
    inputs = [p for pair in TRAIN for p in pair] + [
        EXTERNAL / (f + ".json.gz") for f in ("roster", "sources", "actions", "predictions")
    ]
    signature = {str(p.relative_to(HERE.parents[1]).as_posix()): digest(p) for p in inputs}
    outputs = {f: digest(HERE / f) for f in ("predict.py", "PROTOCOL_RU.md", "model.json", "forecasts.json.gz")}
    store(HERE / "prediction-seal.json", dict(inputs=signature, outputs=outputs))
    print("training issues", len(train_ids), "training", stats, "cells", len(table), "prefixes",
          {family: len(rows) for family, rows in out.items()})


if __name__ == "__main__":
    main()
