import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parents[1] / "graph_memory_round83" / "benchmark"
HASHES = {
    "blind.json.gz": "57b6d9ab1b9eb6d8a35e5599ea75263fce7311143e29293c566dcfb94e00d14a",
    "labels.json.gz": "96a84f823cab7796f14d1ff3955db8e87f2cf0bf074617376b5df0c6abe5d99f",
    "budget/requests.json.gz": "832ba3e328149d0010abaf1b6e4d8aba4fd602f7a5c382e32f22645ca5ec4e9f",
}


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def prior_bytes(name):
    blob = (PRIOR / name).read_bytes()
    if digest(blob) != HASHES[name]:
        raise ValueError(f"Different R83 input: {name}")
    return gzip.decompress(blob)


def load(name):
    blob = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(blob) if name.endswith(".gz") else blob)


def persist(name, value, verify):
    if verify:
        if load(name) != value:
            raise ValueError("Reproduction mismatch: " + name)
        return
    data = (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode()
    with (HERE / name).open("xb") as file:
        file.write(gzip.compress(data, mtime=0) if name.endswith(".gz") else data)


def cohorts():
    splits = json.loads(prior_bytes("budget/requests.json.gz"))["batches"]["answerable"]
    dev, test = splits["dev"], splits["test"]
    assert len(dev) == 125 and len(test) == 345 and set(dev).isdisjoint(test)
    return {**splits, "abs": sorted(set(range(500)) - set(dev) - set(test))}
