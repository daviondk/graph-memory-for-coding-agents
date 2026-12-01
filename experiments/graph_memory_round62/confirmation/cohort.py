"""Produce and re-audit the independent cohort without running any retrieval policy."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
FIRST = HERE.parent / "panel"
EXP = HERE.parents[1]
sys.path.insert(0, str(EXP / "graph_memory_round57/replication"))
from collect import canonical, git, load, remote, save, snapshot

PROJECTS = ("twisted/towncrier", "PyCQA/mccabe", "facelessuser/pymdown-extensions",
            "python-openxml/python-docx", "agronholm/typeguard", "pypa/pyproject-hooks")
PROTOCOL = "a17c82e7377d13c86a7778da7b08ea3bdb2472bb96044b84d1408fdd85abb43a"
ARCHIVE = HERE / "events.json.gz"
OBJECTS = HERE / "raw-objects.json"
EXTENSIONS = {".json", ".jsonl", ".gz", ".md", ".py", ".tex", ".txt"}


def register():
    if (HERE / "heads.json").exists():
        raise SystemExit("Full snapshot hashes have already been registered.")
    rosters = load(FIRST / "selection.json")["source_rosters"].copy()
    rosters["graph_memory_round62/panel/heads.json"] = sorted(load(FIRST / "heads.json"))
    previous = {s.casefold() for names in rosters.values() for s in names}
    assert len(previous) == 84 and previous.isdisjoint(p.casefold() for p in PROJECTS)
    needles = [b for slug in PROJECTS for b in (slug.lower().encode(), slug.lower().replace("/", "__").encode())]
    paths = [EXP/f"graph_memory_round{i}" for i in range(57,62)] + [FIRST]
    count = 0
    for folder in paths:
        for path in folder.rglob("*"):
            if not path.is_file() or path.suffix not in EXTENSIONS:
                continue
            count += 1
            prev = b""
            with (gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb")) as source:
                while data := source.read(1 << 20):
                    chunk = prev + data.lower()
                    assert all(needle not in chunk for needle in needles), path
                    prev = chunk[-80:]
    heads = {slug: remote(slug) for slug in PROJECTS}
    save(HERE / "heads.json", heads)
    save(HERE / "selection.json", dict(earlier_unique=len(previous), scanned_archives=count, prior=rosters,
                                       protocol_sha256=PROTOCOL, heads_sha256=sha256(canonical(heads)).hexdigest()))
    print("Roster and heads pinned; no methods evaluated.")


def review(verify):
    data = load(ARCHIVE) if ARCHIVE.exists() else {}
    stored = load(OBJECTS) if OBJECTS.exists() else {}
    heads = load(HERE / "heads.json")
    lock = load(HERE / "selection.json")
    assert set(heads) == set(PROJECTS)
    assert lock["heads_sha256"] == sha256(canonical(heads)).hexdigest() and lock["protocol_sha256"] == PROTOCOL
    if verify != "local":
        for name in PROJECTS:
            if verify == "collect" and name in data and name in stored:
                continue
            with TemporaryDirectory(prefix="mirror-", dir=HERE) as folder:
                rows, pin, proof, size = snapshot(name, heads[name], folder)
                objects = Counter(git("cat-file", "--batch-all-objects", "--batch-check=%(objecttype)",
                                      repo=Path(folder)/"repo").decode().splitlines())
                assert set(objects) <= {"tag", "commit", "tree"} and objects["commit"] and objects["tree"]
                assert size <= 100*1024**2
            if verify == "network":
                assert rows == data[name] and pin == stored[name]["pin"] and proof == stored[name]["proof"]
                continue
            data[name] = rows
            stored[name] = dict(pin=pin, proof=proof, stored_object_types=dict(objects), temporary_bytes=size)
            save(ARCHIVE, data)
            save(OBJECTS, stored)
    assert set(data) == set(stored) == set(heads)
    for name in PROJECTS:
        rows, audit = data[name], stored[name]
        assert rows[-1][0] == heads[name]["head"] == audit["pin"]["head"] == audit["proof"]["head"]
        assert len(rows) == audit["pin"]["transitions"] == audit["proof"]["transitions"] <= 1024
        assert audit["stored_object_types"].get("blob", 0) == 0
        assert all(paths == sorted(set(paths)) and all(p.endswith(".py") for p in paths) for _, paths in rows)
    hashes = dict(protocol_sha256=PROTOCOL, heads_sha256=lock["heads_sha256"],
                  archive_sha256=sha256(ARCHIVE.read_bytes()).hexdigest(),
                  canonical_events_sha256=sha256(canonical(data)).hexdigest())
    if verify == "collect":
        save(HERE/"seal.json", hashes)
    else:
        assert load(HERE/"seal.json") == hashes
    print(verify, "completed; no retrieval metrics computed.", hashes["archive_sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["pin", "collect", "local", "network"])
    args = parser.parse_args()
    protocol = (HERE / "PROTOCOL_RU.md").read_bytes().replace(b"\r\n", b"\n")
    assert sha256(protocol).hexdigest() == PROTOCOL
    if args.mode == "pin":
        register()
    else:
        review(args.mode)
