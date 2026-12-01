"""Audit independent published baselines on matching release IDs; never merge model candidate sets."""
import argparse
import json
from pathlib import Path
from statistics import mean
import tarfile
from prepare import ARCHIVE, ARCHIVE_HASH, HERE, digest, read, write

PREFIX = "eval/agent_retrieval_bench/"
METRICS = ("Recall@5", "Recall@10", "Recall@20", "MRR")


def compare(archive):
    assert digest(archive) == ARCHIVE_HASH
    tasks = read(HERE/"inputs.json.gz")
    curves = {}
    author = {}
    with tarfile.open(archive, "r|zst") as tar:
        for member in tar:
            name = member.name.removeprefix("./")
            if not name.startswith(PREFIX):
                continue
            file = name.removeprefix(PREFIX)
            if file.endswith("_details.jsonl"):
                method = file.removesuffix("_details.jsonl")
                values = {}
                for row in map(json.loads, tar.extractfile(member)):
                    q = row["sample_id"]
                    assert q not in values
                    assert (row["repo"],row["base_commit"],row["task_type"]) == (tasks[q]["repo"],tasks[q]["base"],tasks[q]["kind"])
                    assert row["candidate_filter"] == "all_files"
                    values[q] = {k:row["metrics"][k] for k in METRICS}
                assert values.keys() == tasks.keys()
                curves[method] = values
            if file.endswith("_summary.json"):
                cut = json.load(tar.extractfile(member))
                assert cut["evaluated"] == len(tasks)
                author[file.removesuffix("_summary.json")] = {g:{k:v[k] for k in METRICS} for g,v in cut["metrics"].items()}
    assert len(curves) == 7 and set(curves) == set(author)
    for m, by_id in curves.items():
        for g, saved in author[m].items():
            ids = [q for q in tasks if g=="overall" or tasks[q]["kind"] == g]
            for k in METRICS:
                assert abs(mean(by_id[q][k] for q in ids) - saved[k]) < 1e-12
    return dict(archive_sha256=ARCHIVE_HASH, ids=len(tasks), candidate_filter="all_files", groups=author)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--archive", type=Path, default=ARCHIVE)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    res = compare(args.archive)
    if args.verify:
        assert res == read(HERE/"reference.json")
    else:
        write(HERE/"reference.json",res)
    for m,row in res["groups"].items():
        print(m, " | ".join(f"{row['overall'][k]:.4f}" for k in METRICS))
