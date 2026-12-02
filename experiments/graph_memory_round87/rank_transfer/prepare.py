"""Translate the approved original top-20 lists to sorted base-tree positions; no labels."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
R63 = EXP / "graph_memory_round63/external"
SOURCES = ("bm25", "lexical", "repomap")


def read(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix == ".gz" else body)


def persist(name, value, verify):
    path = HERE / name
    body = (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
    if verify or path.exists():
        assert read(path) == json.loads(body), name
    else:
        with path.open("xb") as out:
            out.write(gzip.compress(body, mtime=0) if name.endswith(".gz") else body)


def uid(kind, value):
    return sha256(f"r87/Edit2Ripple/{kind}/{value}".encode()).hexdigest()[:20]


def export(git_root):
    prior = read(R63 / "inputs.json.gz")
    assert sha256((R63 / "inputs.json.gz").read_bytes()).hexdigest() == read(R63 / "seal.json")["inputs.json.gz"]
    registries = {}
    tasks = {}
    for q, row in sorted(prior["tasks"].items()):
        if "disabled" in row:
            continue
        base, repo = row["base"], row["repo"]
        if base not in registries:
            repo_dir = git_root / repo.replace("/", "__")
            raw = subprocess.check_output(["git", "-C", str(repo_dir), "ls-tree", "-r", "--name-only", "-z", base])
            assert raw.endswith(b"\0")
            catalog = sorted(p.decode("utf-8", "surrogateescape") for p in raw[:-1].split(b"\0"))
            assert len(set(catalog)) == len(catalog)
            digest = sha256(b"\0".join(p.encode("utf-8", "surrogateescape") for p in catalog)).hexdigest()
            registries[base] = ({p: i for i, p in enumerate(catalog)}, digest)
        ids, digest = registries[base]
        ranks = [[ids[p] for p in row["published"][s]] for s in SOURCES]
        assert all(len(set(r)) == len(r) == 20 for r in ranks)
        key = uid("query", q)
        assert key not in tasks
        tasks[key] = dict(project=uid("repo", repo), base=uid("version", base), catalog_size=len(ids),
                          catalog_sha256=digest, lists=ranks)
    assert len(prior["tasks"]) == 58 and len(tasks) == 54
    return tasks


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--git-root", type=Path, default=Path("D:/CodexResearch/x20-r55-edit-history"))
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    persist("inputs.json.gz", export(args.git_root), args.verify)
    print("Covered every source position on 54 approved queries.")
