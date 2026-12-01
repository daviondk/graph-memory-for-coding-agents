"""Extract only published candidate lists, project pre-query history and seal predictions."""
import argparse
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
DENSE = HERE.parent / "dense_transfer"
sys.path.insert(0, str(DENSE))
import prepare
from prepare import ARCHIVE, ARCHIVE_HASH, digest, read, write
from rank import order

PROTOCOL = "356d5d538c131397f975bc73ffdf71bd34bc0734214d1d61e38de1abebb8308d"
CONTROL = "Qwen3-Embedding-8B"
DENSE_MODELS = ("Qwen3-Embedding-4B", "jina-code-embeddings-0.5b", "nomic-embed-code",
                "pplx-embed-v1-4b")
SPARSE = ("lexical_all_files", "repomap_all_files")
HOLDOUT = DENSE_MODELS + SPARSE
SYSTEMS = HOLDOUT + (CONTROL,)
METHODS = ("native", "fanout", "count")
PREFIX = "eval/agent_retrieval_bench/"


def save(name, value, verify):
    path = HERE / name
    if verify:
        assert read(path) == value, name
    else:
        write(path, value)


def extract(archive):
    assert digest(archive) == ARCHIVE_HASH
    tasks = read(DENSE / "inputs.json.gz")
    skeleton = {q: {k: row[k] for k in ("repo", "base", "kind", "anchors")} for q, row in tasks.items()}
    models = {}
    with tarfile.open(archive, "r|zst") as tar:
        for member in tar:
            name = member.name.removeprefix("./")
            if not (name.startswith(PREFIX) and name.endswith("_details.jsonl")):
                continue
            model = name.removeprefix(PREFIX).removesuffix("_details.jsonl")
            assert model in SYSTEMS and model not in models
            inputs = {}
            for row in map(json.loads, tar.extractfile(member)):
                q = row["sample_id"]
                assert q not in inputs
                meta = skeleton[q]
                assert (row["repo"],row["base_commit"],row["task_type"],row["candidate_filter"]) == (
                    meta["repo"],meta["base"],meta["kind"],"all_files")
                paths = row["top_files"]
                assert len(paths) == len(set(paths)) == 20
                inputs[q] = dict(meta, paths=paths)
            assert inputs.keys() == tasks.keys()
            extra = read(DENSE / "extra-history.json.gz")
            models[model] = prepare.project(inputs, extra)
    assert set(models) == set(SYSTEMS) and len(tasks)==287
    assert models[CONTROL] == tasks
    return models


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--extract", action="store_true")
    args = parser.parse_args()
    assert digest(HERE / "PROTOCOL_RU.md") == PROTOCOL
    if args.extract:
        save("inputs.json.gz",extract(args.archive),args.verify)
    models = read(HERE / "inputs.json.gz")
    ranks = {m: {q: {method: order(row,method) for method in METHODS}
                 for q,row in models[m].items()} for m in SYSTEMS}
    known = read(DENSE / "ranks.json.gz")
    for q, orders in ranks[CONTROL].items():
        assert all(r == known[q][method] for method,r in orders.items())
    save("ranks.json.gz",ranks,args.verify)
    seal = dict(protocol=PROTOCOL, public_protocol_commit="b6145ae0", archive_sha256=ARCHIVE_HASH,
                model_holdout=list(HOLDOUT), control=CONTROL, queries=287, ranks_per_query=20,
                methods=list(METHODS), inputs_sha256=digest(HERE/"inputs.json.gz"),
                ranks_sha256=digest(HERE/"ranks.json.gz"),
                transfer_sha256=digest(HERE/"transfer.py"), base_rank_sha256=digest(DENSE/"rank.py"),
                projection_sha256=digest(DENSE/"prepare.py"))
    save("prediction-seal.json",seal,args.verify)
    print("PASS: seven systems x 287 complete candidate pools; target-free permutations sealed and Qwen8 replayed.")


if __name__=="__main__":
    main()
