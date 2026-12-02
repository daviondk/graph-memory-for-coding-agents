"""Prepare immutable archive writes and local query-routing decisions before SQL grading."""
import argparse
from dataclasses import dataclass, field
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
import tagcodec as tc

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
R83 = EXP / "graph_memory_round83"
ACTIONS = HERE.parent / "actions"
sys.path.insert(0, str(R83 / "codec"))
import forecast as previous

PANELS = ("Cursor3", "Cursor4", "Claude3", "Claude4")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def save(name, value, verify):
    path = HERE / name
    raw = (json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n").encode()
    if verify:
        if read(path) != value:
            raise ValueError(f"Mismatch in {name}")
    else:
        with path.open("xb") as file:
            file.write(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw)


@dataclass
class Source:
    words: tuple
    queries: list = field(default_factory=list)


def cursor(panel):
    files = read(ACTIONS / "seal.json")["files"]
    def load(name):
        path = ACTIONS / name
        if digest(path) != files[name]:
            raise ValueError("Cursor source digest")
        return read(path)
    roster = load("roster.json.gz")
    labels = load("targets.json.gz")
    for sid, blocks in sorted(load("inputs.json.gz").items()):
        entry = roster[sid]
        if entry["run"] != panel[-1] or previous.rt.training_project(entry["project"]):
            continue
        targets = dict(labels[sid])
        sources = []
        for cut, starts, receipts in blocks:
            if sources:
                sources[-1].queries.extend((s, targets[s]) for s in starts if targets[s])
            for end, start, payload in sorted(receipts):
                if start == 0:
                    if end < cut or len(set(payload)) != len(payload):
                        raise ValueError("invalid native search projection")
                    sources.append(Source(tuple(payload)))
        yield sid, entry["task"], entry["project"], sources


def sessions(panel):
    if panel.startswith("Cursor"):
        yield from cursor(panel)
    else:
        for sid, task, project, rows in previous.rt.sessions(panel, False):
            yield sid, task, project, [Source(r.paths, r.queries) for r in rows]


def addresses(panel, sid, rows):
    ids = {x for r in rows for x in r.words} | {q for r in rows for _, q in r.queries}
    if panel.startswith("Cursor"):
        mapped = {x: int(sha256(f"r84/key/{sid}/{x}".encode()).hexdigest()[:13], 16) for x in ids}
    else:
        mapped = {x: x for x in ids}
    if len(set(mapped.values())) != len(ids) or any(x.bit_length() > tc.WIDTH for x in mapped.values()):
        raise ValueError("invalid or colliding projected ID")
    return mapped


def snapshot(verify):
    frozen = {}
    for panel in PANELS:
        for sid, task, project, rows in sessions(panel):
            mapping = addresses(panel, sid, rows)
            sources = []
            for r in rows:
                words = tuple(mapping[x] for x in r.words)
                codes = {m: tc.encode(m, words)[0] for m in tc.MODES} if len(words) == 5 else {}
                calls = []
                for step, x in r.queries:
                    q = mapping[x]
                    call_mask = sum(bool(tc.candidates(m, codes[m], q)) << i
                                    for i, m in enumerate(tc.MODES)) if codes else 0
                    calls.append([step, call_mask])
                sources.append([len(words), {m: code.hex() for m, code in codes.items()}, calls])
            frozen[panel + "/" + sid] = [task, project, sources]
    save("forecasts.json.gz", frozen, verify)
    pins = {f: digest(HERE/f) for f in ("PROTOCOL.md", "tagcodec.py", "snapshot.py", "forecasts.json.gz")}
    archives = {p.relative_to(EXP).as_posix():digest(p) for p in (ACTIONS/"seal.json",
                R83/"codec/forecast.py", R83/"codec/training.json", R83/"codec/sqlcodec.py", R83/"provenance/routing.py")}
    for d in ("next_read_external", "next_read_replication"):
        p = EXP / "graph_memory_round71" / d / "source.json"
        archives[p.relative_to(EXP).as_posix()] = digest(p)
    save("seal.json", dict(files=pins, sources=archives, modes=list(tc.MODES)), verify)
    print("Frozen", len(frozen), "panel-sessions")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    snapshot(cli.parse_args().verify)
