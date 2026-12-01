"""Read the pinned R60 ID-only snapshot, project features separately from outcomes."""
import gzip
import hashlib
import json
from pathlib import Path
from policy import COMPACT, FULL, SKIP, Request

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / "graph_memory_round60" / "benchmark"
PROTOCOL_SHA = "7c03e05958008043fe14867e45bae90296ebb29043e16bb7bcf0e184089feef3"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    raw = path.read_bytes()
    if path.suffix == ".gz":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def encode(name, data):
    indent = None if name.endswith(".gz") else 2
    raw = (json.dumps(data, sort_keys=True, indent=indent, allow_nan=False) + "\n").encode()
    return gzip.compress(raw, mtime=0) if name.endswith(".gz") else raw


def sources():
    assert digest(HERE / "PROTOCOL.md") == PROTOCOL_SHA
    files = ("inputs.json.gz", "labels.json.gz", "source.json", "label-source.json")
    ref = {**read(SRC / "decision-seal.json"), **read(SRC / "result-seal.json")}
    for name in files:
        assert digest(SRC / name) == ref[name], name
    return {f"r60/{name}": ref[name] for name in files}


def load_rows():
    sources()
    inputs = read(SRC / "inputs.json.gz")[:99]
    gold = read(SRC / "labels.json.gz")[:99]
    assert len(inputs) == len(gold) == len({r["task"] for r in inputs}) == 99
    requests, outcomes = [], {}
    for i, (r, y) in enumerate(zip(inputs, gold)):
        assert r["task"] == y["task"]
        rank = r["ranks"]
        leader = rank["fusion"][0]
        votes = sum(rank[k][0] == leader for k in ("fusion", "sparse_fields", "bm25_outcome"))
        compact, full = [r["readers"][k] for k in ("no_edits", "full")]
        assert all(v[0] in rank["fusion"][:5] and v[1] > 0 for v in (compact, full))
        requests.append(Request(i, r["repo"], votes, compact[1], full[1]))
        options = {SKIP: (leader, 0), COMPACT: (compact[0], compact[2]), FULL: (full[0], full[2]),
                   "lexical": (rank["bm25_outcome"][0], 0)}
        labels = y["positive_ids"]
        assert labels
        outcomes[i] = {a: dict(hit=int(d in labels), first=int(d == labels[0]), last=int(d == labels[-1]),
                               guaranteed=int(all(d == key for key in labels)), output=o)
                       for a, (d, o) in options.items()}
    return requests, outcomes
