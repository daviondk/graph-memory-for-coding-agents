"""Common data handling for the frozen inputs, predictions and scorer."""
import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
OLD = EXP / "graph_memory_round69/solver"
PRIOR = EXP / "graph_memory_round70/solver"
sys.path.insert(0, str(OLD))
import design69 as old
import safe69
from design69 import digest


def read(name, parent=HERE):
    buf = (parent/name).read_bytes()
    return json.loads(gzip.decompress(buf) if name.endswith(".gz") else buf)


def save(name, value):
    buf = (json.dumps(value, ensure_ascii=False, sort_keys=True,
                      indent=None if name.endswith(".gz") else 2) + "\n").encode()
    (HERE/name).write_bytes(gzip.compress(buf, mtime=0) if name.endswith(".gz") else buf)


def fingerprints(names):
    return {f:digest((HERE/f).read_bytes()) for f in names}


def verify(name):
    for f, h in read(name).items():
        assert digest((HERE/f).read_bytes()) == h, f
