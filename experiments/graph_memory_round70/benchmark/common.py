"""Common deterministic I/O for the signed-edit retrieval experiment."""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
DATA = Path("D:/CodexResearch/x20-swe-context")
ARCHIVE = Path("D:/CodexResearch/x20-bench-workspace/work")
SWE = ARCHIVE / "sota_round/swe_context"
TIME = ARCHIVE / "memory_next/transfer"
FIELDS = ("unsigned", "positive", "negative", "placebo")


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def read(path):
    data = path.read_bytes()
    if path.suffix == ".gz":
        data = gzip.decompress(data)
    return json.loads(data)


def save(path, value):
    if path.suffix == ".gz":
        raw = json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
        raw = gzip.compress(raw, mtime=0)
    else:
        raw = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
    path.write_bytes(raw)


def hashes(files):
    return {name: sha((HERE / name).read_bytes()) for name in files}
