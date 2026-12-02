"""Seal all route decisions before any join of Reads to older source members."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

from plans import HERE, PLANS, Client
import snapshot


def compact(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


def hashfile(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name):
    data = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith(".gz") else data)


def save(name, value, verify):
    if verify:
        if load(name) != value:
            raise ValueError(f"{name} did not reproduce")
        return
    data = compact(value) + b"\n"
    with (HERE/name).open("xb") as file:
        file.write(gzip.compress(data, mtime=0) if name.endswith(".gz") else data)


def inputs():
    folder = HERE.parent / "codec"
    pinned = snapshot.read(folder / "seal.json")
    for name, sha in pinned["files"].items():
        assert hashfile(folder / name) == sha
    for path, sha in pinned["sources"].items():
        assert hashfile(snapshot.EXP / path) == sha
    for panel in snapshot.PANELS:
        for sid, task, project, sources in snapshot.sessions(panel):
            mapping = snapshot.addresses(panel, sid, sources)
            rows = [(tuple(mapping[x] for x in src.words), [(i, mapping[q]) for i, q in src.queries])
                    for src in sources]
            yield panel, sid, task, project, rows


def predictions():
    out = {}
    for panel, sid, task, project, rows in inputs():
        clients = [Client(mode) for mode in PLANS]
        records = []
        for words, queries in rows:
            for client in clients:
                client.write(words)
            calls = [[step, sum(int(client.route(q)[0]) << i for i, client in enumerate(clients))]
                     for step, q in queries]
            records.append([len(words), calls])
        out[panel + "/" + sid] = [task, project, hashlib.sha256(compact(rows)).hexdigest(), records]
    return out


def seal():
    files = ("PROTOCOL_RU.md", "plans.py", "freeze.py", "forecasts.json.gz")
    return dict(prior_seal=hashfile(HERE.parent/"codec"/"seal.json"), modes=list(PLANS),
                files={name: hashfile(HERE/name) for name in files})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    forecasts = predictions()
    save("forecasts.json.gz", forecasts, args.verify)
    save("seal.json", seal(), args.verify)
    print("Route trajectories:", len(forecasts), "panel-sessions.")
