"""Round 83. Numeric artifacts are portable; original source paths are configurable."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path("D:/CodexResearch/x20-longmemeval-dretr/longmemeval_s_cleaned.json")
ARCHIVE = Path("D:/CodexResearch/x20-bench-workspace/work/sota_round")


def digest(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def filehash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(name):
    p = HERE / name
    with (gzip.open if p.suffix == ".gz" else open)(p, "rt", encoding="utf-8") as f:
        return json.load(f)


def store(name, value, verify):
    p = HERE / name
    if verify:
        if read(name) != value:
            raise ValueError(f"{name} did not reproduce")
        return
    if p.suffix == ".gz":
        data = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        with p.open("xb") as f, gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0) as g:
            g.write(data)
    else:
        with p.open("x", encoding="utf-8", newline="\n") as f:
            json.dump(value, f, indent=2, ensure_ascii=False)
            f.write("\n")


def arguments(sources=False):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify", action="store_true", help="check the saved output in memory")
    if sources:
        p.add_argument("--data", type=Path, default=DATA)
        p.add_argument("--archive", type=Path, default=ARCHIVE)
    return p.parse_args()


def load_source(path, key):
    size, sha = read("sources.json")["files"][key]
    if path.stat().st_size != size or filehash(path) != sha:
        raise ValueError(f"source mismatch for {key}")
    with path.open(encoding="utf-8") as f:
        if path.suffix == ".jsonl":
            return [json.loads(line) for line in f if line.strip()]
        return json.load(f)

