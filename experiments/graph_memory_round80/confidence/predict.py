"""Seal label-free forecasts for every node, looking only at strict search ancestors."""
import argparse
from collections import Counter
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
EXP = ROUND.parent
R79 = EXP / "graph_memory_round79/write/branches"
SOURCE = EXP / "graph_memory_round73/robust_external/sources.json.gz"
OTHER = EXP / "graph_memory_round73/online/trees.json.gz"
ALIAS = EXP / "graph_memory_round77/imports/aliases.json.gz"
EXTERNAL = ALIAS.parent / "multiread/external-aliases.json.gz"
sys.path.insert(0, str(ROUND / "margin"))
from operators import conditional, distances, layout, packed, scalar_keys, worlds


def load(p):
    b = p.read_bytes()
    return json.loads(gzip.decompress(b) if p.suffix == ".gz" else b)


def raw(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()


def save(p, v, verify):
    b = raw(v) + b"\n"
    if verify:
        assert (gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()) == b, p
    else:
        p.write_bytes(gzip.compress(b, mtime=0) if p.suffix == ".gz" else b)


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def structural():
    allow = load(ALIAS)
    allow["independent"] = load(EXTERNAL)
    banks = load(SOURCE)
    banks["independent"] = load(OTHER)
    for family, ids in sorted(allow.items()):
        seen = set()
        for src in banks[family]:
            uid = sha256(("R77-task/" + src["id"]).encode()).hexdigest()[:24]
            if uid not in ids:
                continue
            assert uid not in seen and (src.get("raw_sha256") or src.get("sha")) == ids[uid]["trace_sha256"]
            seen.add(uid)
            if family == "codestory":
                sections = {}
                for j, s in enumerate(src["sections"]):
                    if not s["align"] or not s["first"]:
                        continue
                    nodes = {n["id"]: n for n in s["nodes"]}
                    seq = [nodes[i] for i in s["first"]]
                    assert all(n["fully_observed"] for n in seq)
                    assert all(y["parent"] == x["id"] for x, y in zip(seq, seq[1:]))
                    sections[j] = seq
            else:
                sections = {0: src["nodes"]}
            yield family, uid, sections
        assert seen == set(ids)


def forecast(history):
    if not history:
        return dict(pool=[], n_search=0, leader=None, last=None, radius=None, gap=None)
    n = len(history)
    events = [(len(row), row) for row in history]
    case = events, 1 << (n - 1), [1 << i for i in range(n - 1)]
    owner, scale = layout(*case)
    keys = scalar_keys(events, owner, scale)
    order = sorted(keys, key=keys.get, reverse=True)
    leader, masks = packed(case)
    other = conditional(case)
    assert leader == other[0] == order[0] and distances(other) == distances((leader, masks))
    if n - 1 <= 8:
        exhaustive = worlds(case)
        assert exhaustive[0] == leader and distances(exhaustive) == distances((leader, masks))
    gap = None
    if len(order) > 1:
        gap = Fraction(keys[leader][0] - keys[order[1]][0], scale)
        gap = [gap.numerator, gap.denominator]
    radius = min((m.bit_count() for m in masks.values() if m is not None), default=None)
    return dict(pool=sorted(keys), n_search=n, leader=leader, last=history[-1][0], radius=radius, gap=gap)


def predict(verify):
    all_rows = []
    for family, uid, sections in structural():
        rows = []
        for section, nodes in sorted(sections.items()):
            tree = {v["id"]: v for v in nodes}
            children = Counter(v["parent"] for v in nodes)
            for key, node in sorted(tree.items()):
                anc, visited = [], {key}
                parent = node["parent"]
                while parent in tree:
                    assert parent not in visited
                    visited.add(parent)
                    anc.append(parent)
                    parent = tree[parent]["parent"]
                anc.reverse()
                chain = anc + [key]
                segment = chain[0]
                for a, b in zip(chain, chain[1:]):
                    if children[a] > 1:
                        segment = b
                history = [tree[i]["fs"] for i in anc if tree[i]["fs"]]
                assert all(len(set(r)) == len(r) for r in history)
                tids = [tree[i].get("tid") for i in anc]
                if tids and not tids[0]:
                    tids = tids[1:]
                fp = lambda a: sha256(repr(a).encode()).hexdigest()[:20]
                rows.append(dict(node=[section, key], depth=len(anc), segment=segment,
                                 call=fp(node["tid"]) if node.get("tid") else None,
                                 prefix=fp(tids) if all(tids) else None,
                                 search_sha=sha256(raw(history)).hexdigest()[:24], **forecast(history)))
        all_rows.append(dict(family=family, uid=uid, rows=rows))
    assert len(all_rows) == 68 and sum(len(r["rows"]) for r in all_rows) == 3298
    pred = HERE / "predictions.json.gz"
    save(pred, all_rows, verify)
    inputs = [SOURCE, OTHER, ALIAS, EXTERNAL, ROUND / "margin/operators.py", HERE / "PROTOCOL_RU.md", HERE / "predict.py", pred]
    save(HERE / "seal.json", {p.relative_to(EXP).as_posix(): sha(p) for p in inputs}, verify)
    print("All 3298 nodes in 68 trajectories forecast without target, action or grade files.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    predict(cli.parse_args().verify)
