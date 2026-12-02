"""Shared dataset and policy definitions pinned by the earlier preregistered protocol."""
import gzip
import json
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
OLD=HERE.parent/"solver"
sys.path.insert(0,str(OLD))
import design69 as design
import safe69
from design69 import MODES, digest


def read(name, folder=HERE):
    buf=(folder/name).read_bytes()
    return json.loads(gzip.decompress(buf) if name.endswith(".gz") else buf)


def write(name,obj):
    data=(json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=None if name.endswith(".gz") else 2)+"\n").encode()
    (HERE/name).write_bytes(gzip.compress(data,mtime=0) if name.endswith(".gz") else data)
