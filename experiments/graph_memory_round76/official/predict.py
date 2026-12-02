"""Replay released file hand-offs, using only path lists and instance keys."""
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path, PurePosixPath
from urllib.request import urlopen
import gzip
import hashlib
import json

ROOT = Path(__file__).resolve().parent
LOC = "https://raw.githubusercontent.com/gersteinlab/LocAgent/4935b557326c154bad8e8dcf3747cc8d32d1f387/"
ISS = "https://raw.githubusercontent.com/mohammad-nour-alawad/IssueLoc-bench/bd546b8ec1067eb4690cc0677a05320e88e35ff4/"
OUTPUT = "evaluation/loc_output/locagent/claude_3-5/loc_outputs.jsonl"
METHODS = ("BASE", "DIR", "FREQ", "MEM", "SHAM")


def fetch(url):
    with urlopen(url, timeout=60) as response:
        return response.read()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save_rows(name, rows):
    data = b"".join((json.dumps(x, separators=(",", ":"), ensure_ascii=True) + "\n").encode() for x in rows)
    # Use canonical JSONL hash independent of the platform gzip header.
    (ROOT / name).write_bytes(gzip.compress(data, mtime=0))
    return digest(data)


def load_rows(name):
    return [json.loads(x) for x in gzip.decompress((ROOT / name).read_bytes()).splitlines()]


def key_parts(key):
    repo, pr = key.rsplit("-", 1)
    return repo, int(pr)


def pair(a, b):
    return tuple(sorted((a, b)))


class Memory:
    def __init__(self):
        self.files = Counter()
        self.dirs = Counter()
        self.file_pairs = Counter()
        self.dir_pairs = Counter()

    def write(self, files):
        files = set(files)
        dirs = {str(PurePosixPath(f).parent) for f in files}
        self.files.update(files)
        self.dirs.update(dirs)
        self.file_pairs.update(combinations(sorted(files), 2))
        self.dir_pairs.update(combinations(sorted(dirs), 2))

    def rank(self, files):
        order = list(range(len(files)))
        if not files:
            return {m: order for m in METHODS}

        anchor = files[0]
        inventory = sorted(set(self.files).union(files))
        sham = inventory[(inventory.index(anchor) + 1) % len(inventory)]

        def scores(method, f):
            a = sham if method == "SHAM" else anchor
            ad, fd = str(PurePosixPath(a).parent), str(PurePosixPath(f).parent)
            if method == "BASE":
                return (0,)
            if method == "FREQ":
                return (self.files[f],)
            if method == "DIR":
                return (ad == fd,)
            co_dirs = self.dir_pairs[pair(ad, fd)] if ad != fd else 0
            return (self.file_pairs[pair(a, f)], co_dirs if co_dirs >= 2 else 0, ad == fd)

        # The anchor-directory count is a shared denominator among companions.
        return {m: [0] + sorted(order[1:], key=lambda i: scores(m, files[i]), reverse=True)
                for m in METHODS}


def main():
    source = fetch(LOC + OUTPUT)
    selected = [{"id": x["instance_id"], "files": x["found_files"]}
                for x in map(json.loads, source.splitlines())]
    assert len({r["id"] for r in selected}) == len(selected) == 300
    selected.sort(key=lambda r: key_parts(r["id"]))
    memory = defaultdict(Memory)
    rows = []
    for row in selected:
        repo, _ = key_parts(row["id"])
        orders = memory[repo].rank(row["files"])
        assert all(sorted(order) == list(range(len(row["files"]))) for order in orders.values())
        rows.append({"id": row["id"], "orders": orders})
        memory[repo].write(row["files"])
    manifest = {
        "source_sha256": digest(source),
        "projection_jsonl_sha256": save_rows("inputs.jsonl.gz", selected),
        "prediction_jsonl_sha256": save_rows("predictions.jsonl.gz", rows),
        "instances": len(rows),
        "repositories": len(memory),
        "methods": METHODS,
    }
    (ROOT / "prediction_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest))


if __name__ == "__main__":
    main()
