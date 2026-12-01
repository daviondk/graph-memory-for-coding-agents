"""Create pre-label static retrieval inputs from the published release and verified Git history."""
from collections import Counter, defaultdict
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
R55 = EXP / "graph_memory_round55" / "benchmark_history"
R56 = EXP / "graph_memory_round56" / "code2test"
sys.path.append(str(R56))
import history as git_history

ARCHIVE = Path("D:/CodexResearch/x20-r54-trace-choice/agent_retrieval_bench.tar.zst")
ARCHIVE_HASH = "17389762ef87795de1a5d604fc1c9a26942b3e635b3c4ce4a0f59f8d456b555b"
PROTOCOL_HASH = "bd5e6d78b2d90ae908b514a92bd8bd4d2f7b7e34d765871eb81e2e4a277ffefe"
DETAILS = "eval/agent_retrieval_bench/Qwen3-Embedding-8B_details.jsonl"
SAMPLES = "benchmark/agent_retrieval_bench/samples.jsonl"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def write(path, obj):
    packed = path.suffix == ".gz"
    data = (json.dumps(obj, sort_keys=True, indent=None if packed else 2,
                       separators=(",", ":") if packed else None) + "\n").encode()
    path.write_bytes(gzip.compress(data, mtime=0) if packed else data)


def published_inputs(archive):
    assert digest(archive) == ARCHIVE_HASH
    tasks = {}
    orders = {}
    with tarfile.open(archive, "r|zst") as tar:
        for member in tar:
            name = member.name.removeprefix("./")
            if name == SAMPLES:
                for row in map(json.loads, tar.extractfile(member)):
                    kind, query = row["task_type"], row["query"]
                    if kind == "code2test":
                        anchors = query["implementation_files"] if "implementation_files" in query else [query["changed_file"]]
                    elif kind == "comment2context":
                        assert query["given_file"] == query["path"]
                        anchors = [query["given_file"]]
                    else:
                        assert kind == "trace2code"
                        anchors = []
                    assert all(isinstance(p, str) and p for p in anchors)
                    assert row["id"] not in tasks
                    tasks[row["id"]] = dict(repo=row["repo"], base=row["base_commit"], kind=kind, anchors=sorted(set(anchors)))
            if name == DETAILS:
                for row in map(json.loads, tar.extractfile(member)):
                    order = row["top_files"]
                    assert row["candidate_filter"] == "all_files" and len(order) == len(set(order)) == 20
                    assert row["sample_id"] not in orders
                    orders[row["sample_id"]] = (row["repo"], row["base_commit"], row["task_type"], order)
    assert set(tasks) == set(orders) and len(tasks) == 287
    for q, row in tasks.items():
        repo, base, kind, paths = orders[q]
        assert (repo, base, kind) == (row["repo"], row["base"], row["kind"])
        row["paths"] = paths
    return tasks


def archived_history():
    records = read(R55 / "history.json.gz")
    for base, row in read(R56 / "histories.json.gz").items():
        if base in records:
            assert records[base] == row
        records[base] = row
    return records


def collect_missing(tasks, scratch):
    cachefile = HERE / "extra-history.json.gz"
    receiptfile = HERE / "acquisition.json"
    archived = archived_history()
    needed = sorted({(x["repo"], x["base"]) for x in tasks.values() if x["anchors"] and x["base"] not in archived})
    assert len(needed) == 31
    existing = read(cachefile) if cachefile.exists() else {}
    receipts = read(receiptfile) if receiptfile.exists() else {}
    scratch.mkdir(parents=True, exist_ok=True)
    by_repo = defaultdict(list)
    for repo, base in needed:
        if base not in existing and base not in receipts:
            by_repo[repo].append(base)
    for name in sorted(by_repo):
        with tempfile.TemporaryDirectory(dir=scratch, prefix="metadata-") as work:
            folder = Path(work).resolve()
            assert folder.parent == scratch.resolve() and folder.name.startswith("metadata-")
            git_history.git(folder, "init", "--quiet", "--bare")
            git_history.git(folder, "remote", "add", "origin", "https://github.com/" + name + ".git")
            git_history.git(folder, "config", "remote.origin.promisor", "true")
            git_history.git(folder, "config", "remote.origin.partialclonefilter", "blob:none")
            git_history.git(folder, "config", "gc.auto", "0")
            for base in by_repo[name]:
                start = time.monotonic()
                before = sum(x.stat().st_size for x in folder.rglob("*") if x.is_file())
                try:
                    if shutil.disk_usage(scratch).free < 70 * 1024**2:
                        raise OSError("disk budget")
                    record = git_history.events(folder, base)
                    assert record["history"][0][0] == base and len(record["history"]) <= 64
                    existing[base] = dict(repo=name, base=base, **record)
                    outcome = "ok"
                except (OSError, ValueError, TimeoutError, git_history.subprocess.SubprocessError) as error:
                    outcome = type(error).__name__
                after = sum(x.stat().st_size for x in folder.rglob("*") if x.is_file())
                receipts[base] = dict(repo=name, result=outcome, seconds=round(time.monotonic()-start, 3),
                                      bare_directory_byte_delta=after-before, bare_directory_bytes=after)
                write(cachefile, existing)
                write(receiptfile, receipts)
                print(name, base[:8], outcome, receipts[base]["seconds"], flush=True)
    assert set(needed) == {(x["repo"], b) for b, x in receipts.items()}
    return existing


def project(tasks, extra):
    history = archived_history()
    assert not (set(history) & set(extra))
    history.update(extra)
    for task in tasks.values():
        task["events"] = []
        if not task["anchors"]:
            task["status"] = "no_structured_anchor"
            continue
        if task["base"] not in history:
            task["status"] = "no_history"
            continue
        record = history[task["base"]]
        source = record["history"]
        assert (task["repo"], task["base"]) == (record["repo"], record["base"])
        assert source[0][0] == task["base"] and 0 < len(source) <= 64
        task["status"] = "archived" if task["base"] not in extra else "acquired"
        task["prefix_length"] = len(source)
        paths = {p: i for i, p in enumerate(task["paths"])}
        for anchor in task["anchors"]:
            slots = []
            for rev, m, changed in source:
                if 2 <= m <= 20 and anchor in changed:
                    assert len(set(changed)) == len(changed) == m
                    slots.append([rev, m, sorted(paths[p] for p in changed if p in paths and p not in task["anchors"])])
                    if len(slots) == 8:
                        break
            task["events"].append(slots)
    return tasks


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--archive", type=Path, default=ARCHIVE)
    cli.add_argument("--scratch", type=Path, default=Path("D:/CodexResearch/x20-r63-dense-git"))
    cli.add_argument("--fetch", action="store_true", help="Acquire the 31 additional exact histories")
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    assert digest(HERE / "PROTOCOL_RU.md") == PROTOCOL_HASH
    tasks = published_inputs(args.archive)
    extra = collect_missing(tasks, args.scratch) if args.fetch else read(HERE / "extra-history.json.gz")
    assert len(read(HERE / "acquisition.json")) == 31
    rows = project(tasks, extra)
    if args.verify:
        assert rows == read(HERE / "inputs.json.gz")
    else:
        write(HERE / "inputs.json.gz", rows)
    print(Counter(r["status"] for r in rows.values()))
