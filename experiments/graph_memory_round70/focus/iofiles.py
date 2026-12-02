import gzip
import json
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def store(path, data):
    if path.suffix == ".gz":
        raw = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        raw = gzip.compress(raw, mtime=0)
    else:
        raw = (json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()
    path.write_bytes(raw)
