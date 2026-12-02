import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
DATA = Path("D:/CodexResearch/x20-swe-context")
ARCHIVE = Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context")
OLD = EXP / "graph_memory_round60/benchmark"
FIELDS = ("linked", "flattened", "rewired", "matched_success")


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def read(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix == ".gz" else body)


def save(path, value):
    if path.suffix == ".gz":
        data = json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
        path.write_bytes(gzip.compress(data, mtime=0))
    else:
        path.write_bytes((json.dumps(value, sort_keys=True, indent=2) + "\n").encode())


def pins(names):
    return {n: sha((HERE / n).read_bytes()) for n in names}
