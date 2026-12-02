import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
R84 = EXP/"graph_memory_round84"


def require(ok, label):
    if not ok:
        raise ValueError(label)


def read(path):
    path = Path(path)
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix==".gz" else path.read_bytes())


def save(name, value, verify):
    path = HERE/name
    if verify:
        require(read(path)==value, f"did not reproduce {name}")
        return
    raw = (json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()
    with path.open("xb") as f:
        f.write(gzip.compress(raw,mtime=0) if path.suffix == ".gz" else raw)


def hashfile(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def anon(kind, value):
    return hashlib.sha256(f"swe-rebench-r71/{kind}/{value}".encode()).hexdigest()[:20]


def slug(repo):
    import re
    s = repo.lower().rstrip("/")
    require(re.fullmatch(r"[a-z0-9._-]+/[a-z0-9._-]+",s), "invalid repository name")
    return s


def sessions():
    """Yield run, sid, opaque task/project IDs, new-project flag, and chronological sources."""
    catalog = read(HERE/"catalog.json.gz")["selected"]
    for sid,records in sorted(read(HERE/"inputs.json.gz").items()):
        meta = catalog[sid]
        rows = [(tuple(words),calls) for words,calls in records]
        yield str(meta["run"]),sid,meta["task"],meta["project"],not meta["prior_project"],rows
