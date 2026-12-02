from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
PANEL = EXP / "graph_memory_round73/robust_external"
R76 = EXP / "graph_memory_round76/action"
R72 = EXP / "graph_memory_round72"
VER = Path("D:/CodexResearch/x20-round4-verified.parquet")
DROP = {"django__django-12143", "django__django-13406", "django__django-16661"}
SENSITIVE = re.compile(r"(?:^|[/_.-])(?:auth|authentication|authorization|security|csrf|xss|ssrf|crypto|cryptography|passwords?|credentials?|vuln\w*|exploit\w*|injection|malware|payload|secrets?)(?:[/_.-]|$)", re.I)


def anon(text):
    return sha256(text.encode()).hexdigest()[:24]


def task(q):
    return anon("R77-task/" + q)


def safe(path):
    return path.endswith(".py") and not SENSITIVE.search(path) and not path.startswith(("/", ".")) and ".." not in path.split("/")


def read(f):
    b = f.read_bytes()
    return json.loads(gzip.decompress(b) if f.suffix == ".gz" else b)


def save(f, value):
    b = (json.dumps(value, separators=(",", ":"), sort_keys=True, ensure_ascii=True) + "\n").encode()
    if f.suffix == ".gz":
        b = gzip.compress(b, mtime=0)
    if "--verify" in sys.argv:
        assert f.read_bytes() == b, f
    else:
        f.write_bytes(b)


def roster():
    return {f:[r for r in rows if r["id"] not in DROP] for f,rows in read(PANEL / "roster.json.gz")["rows"].items()}


def sig(f):
    return sha256(f.read_bytes()).hexdigest()
