"""Bind coordinate-only R57 trajectories to official base commits and retrieve their ancestors."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0, str(EXP / "graph_memory_round57/replication"))
from collect import canonical, git, load, save, snapshot

COORDINATES = EXP / "graph_memory_round57/agent_trace/prefixes.json.gz"
TRAJECTORY_SOURCES = COORDINATES.with_name("sources.json")
REPO = "sphinx-doc/sphinx"
DATASET = "princeton-nlp/SWE-bench_Verified"
REVISION = "c104f840cc67f8b6eec6f759ebc8b2693d585d4a"
PARQUET = "data/test-00000-of-00001.parquet"
FILE_SHA = "a45b1fe4e2f0c8390b2b2938ac83e92ed5979000856808f3679c07812e9e6dcd"
PROTOCOL_SHA = "c6bdaff1c2cea27180c0142fbda74d6c34f303a021c365251833ac38b7201ec5"


def sessions():
    cases = [t for t in load(COORDINATES) if t["repo"] == REPO]
    counts = Counter(t["issue"] for t in cases)
    issues = sorted((i for i, n in counts.items() if n == 2), key=lambda i: int(i.rsplit("-", 1)[1]))[:4]
    assert len(issues) == 4
    actor_pairs = [{t["actor"] for t in cases if t["issue"] == i} for i in issues]
    assert all(pair == actor_pairs[0] and len(pair) == 2 for pair in actor_pairs)
    return {i: sorted((t for t in cases if t["issue"] == i), key=lambda t: t["actor"]) for i in issues}


def windows(trace):
    return [(step, event[1], event[2][0][0], event[2][-1][0]) for step, event in enumerate(trace["events"])
            if len(event) == 3 and event[2]]


def bind(file):
    import pyarrow as pa
    import pyarrow.parquet as pq

    data = file.read_bytes() if file else urlopen(
        f"https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}/{PARQUET}", timeout=60).read()
    assert sha256(data).hexdigest() == FILE_SHA
    columns = ["instance_id", "repo", "base_commit"]
    source_rows = pq.read_table(pa.BufferReader(data), columns=columns).to_pylist()
    groups = sessions()
    bases = {r["instance_id"]: r["base_commit"] for r in source_rows if r["repo"] == REPO and r["instance_id"] in groups}
    assert set(bases) == set(groups) and len(set(bases.values())) == 4
    original = load(TRAJECTORY_SOURCES)
    links = {f"{t['issue']}/{t['actor']}": (original["archive_origin"] + t["key"], t["sha256"]) for t in original["sources"]
             if t["issue"] in bases}
    assert len(links) == 8
    return dict(repository=REPO, dataset=DATASET, revision=REVISION, parquet=PARQUET, sha256=FILE_SHA,
                columns=columns, bases=bases, trajectories=links, protocol_sha256=PROTOCOL_SHA,
                coordinates_sha256=sha256(COORDINATES.read_bytes()).hexdigest())


def gather(issue, base, paths):
    assert re.fullmatch(r"[a-f0-9]{40}", base)
    pin = dict(head=base, url=f"https://github.com/{REPO}.git")
    with TemporaryDirectory(prefix="fetch-", dir=HERE) as folder:
        rows, lock, raw_audit, _ = snapshot(REPO, pin, folder)
        repo = Path(folder) / "repo"
        listing = git("ls-tree", "-r", "--name-only", "-z", base, repo=repo)
        filenames = {p.decode("utf8", "surrogateescape") for p in listing.split(b"\0") if p}
        types = Counter(git("cat-file", "--batch-all-objects", "--batch-check=%(objecttype)", repo=repo).decode().splitlines())
        assert set(types) == {"commit", "tree"}
        assert rows[-1][0] == base
        return dict(issue=issue, lock=lock, raw_object_audit=raw_audit, cached_object_types=sorted(types),
                    base_tree_names_sha256=sha256(listing).hexdigest(), base_tree_names=len(filenames),
                    observed_path_membership={p: p in filenames for p in sorted(paths)}, rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["bind", "collect"])
    parser.add_argument("--parquet", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    protocol = (HERE / "PROTOCOL_RU.md").read_bytes().replace(b"\r\n", b"\n")
    assert sha256(protocol).hexdigest() == PROTOCOL_SHA
    if args.mode == "bind":
        obj = bind(args.parquet)
        name = HERE / "sources.json"
        if args.verify:
            assert load(name) == json.loads(canonical(obj))
        else:
            save(name, obj)
        return
    bases = load(HERE / "sources.json")["bases"]
    groups = sessions()
    for issue in groups:
        dest = HERE / (issue + ".json.gz")
        if dest.exists() and not args.verify:
            continue
        paths = {p for t in groups[issue] for _, p, _, _ in windows(t)}
        result = gather(issue, bases[issue], paths)
        if args.verify:
            assert load(dest) == result
        else:
            save(dest, result)
        print(issue, bases[issue], result["lock"]["transitions"], flush=True)


if __name__ == "__main__":
    main()
