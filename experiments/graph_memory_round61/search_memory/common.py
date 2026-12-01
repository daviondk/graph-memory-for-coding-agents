import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
R57 = HERE.parents[1] / "graph_memory_round57" / "agent_trace"
SEARCH = ("find_file", "search_dir")
PROTOCOL = "6dff733abd7dc644657f7ffb2b9b5546be0080e1173609bac60ce27b183e6f77"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    b = path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix == ".gz" else b)


def encode(name,obj):
    data = (json.dumps(obj,sort_keys=True,indent=None if name.endswith(".gz") else 2)+"\n").encode()
    return gzip.compress(data,mtime=0) if name.endswith(".gz") else data


def write(files):
    for name,value in files.items():
        (HERE / name).write_bytes(encode(name,value))
