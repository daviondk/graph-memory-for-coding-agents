"""Shared UTF-8 data format. Gzip output carries no timestamp."""
from pathlib import Path
import gzip
import json

ROOT = Path(__file__).resolve().parent
R71 = ROOT.parent/"graph_memory_round71"


def read(path):
    path = Path(path)
    buf = path.read_bytes()
    return json.loads(gzip.decompress(buf) if path.suffix==".gz" else buf)


def save(path, record, verify=False):
    path = Path(path)
    data = (json.dumps(record, sort_keys=True, separators=(",",":"), ensure_ascii=True)+"\n").encode()
    if verify:
        old = path.read_bytes()
        assert (gzip.decompress(old) if path.suffix==".gz" else old)==data, path
    else:
        path.write_bytes(gzip.compress(data,mtime=0) if path.suffix==".gz" else data)
