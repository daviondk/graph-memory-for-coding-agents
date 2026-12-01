"""Sealed file orders using only past co-change, base retrieval ranks and UTF-8 byte lengths."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import json
from pathlib import Path
import tarfile

from prepare import BENCH, HERE, RETRIEVERS, digest, read, write
from rank import order

COST_PROTO = "6384577475a4cecd243e8c24ffa6e2403c5614d5d0152bf6a30ae54fc931c419"
ARMS = ("base", "count", "shortest", "base_cost", "count_cost")


def select_bodies(archive, paths):
    documents = defaultdict(dict)
    with tarfile.open(archive, "r|zst") as tar:
        for member in tar:
            if not member.name.startswith("./corpus/") or not member.name.endswith(".chunks.jsonl"):
                continue
            base = member.name.rsplit("/", 1)[1].split(".")[0]
            if base not in paths:
                continue
            for line in tar.extractfile(member):
                row = json.loads(line)
                if row["kind"] == "file" and row["path"] in paths[base]:
                    documents[base][row["path"]] = row.get("text") or ""
    return documents


def dimensions(archive, tasks):
    needed = defaultdict(set)
    for task in tasks.values():
        for candidates in task.get("published", {}).values():
            needed[task["base"]].update(candidates)
    documents = select_bodies(archive, needed)
    return {base: {p: [len(documents[base][p].encode("utf-8")), int(bool(documents[base][p]))]
                   if p in documents[base] else None for p in paths} for base, paths in needed.items()}


def rerank(task, source, sizes):
    candidates = task["published"][source]
    positions = {p: i for i, p in enumerate(candidates, 1)}
    counts = Counter(p for _, m, related in task["events"] if m > 1 for p in related if p in positions)
    relevance = {p: Fraction(1, 8 + i) for p, i in positions.items()}
    combined = {p: r + (Fraction(1, 9 + sum(n > counts[p] for n in counts.values())) if counts[p] else 0)
                for p, r in relevance.items()}
    prices = {p: len(("### " + p + "\n").encode("utf-8")) + sum(sizes[p]) if sizes[p] is not None else None
              for p in candidates}
    def arrange(key):
        mobile = sorted((p for p in candidates if p != task["anchor"]), key=key)
        if task["anchor"] in positions:
            mobile.insert(positions[task["anchor"]]-1, task["anchor"])
        return [positions[p] for p in mobile]

    proposals = dict(base=list(range(1, 21)), count=arrange(lambda p: -combined[p]))
    assert proposals["count"] == order(candidates, task["anchor"], task["events"], "count")
    proposals["shortest"] = arrange(lambda p: (prices[p] is None, prices[p] or 0))
    for name, scores in (("base_cost", relevance), ("count_cost", combined)):
        proposals[name] = arrange(lambda p: (prices[p] is None, -scores[p]**2 / (prices[p] or 1)))
    assert all(sorted(v) == proposals["base"] for v in proposals.values())
    return proposals


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, default=BENCH)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--rehydrate", action="store_true")
    args = parser.parse_args()
    assert digest(HERE/"COST_PROTOCOL_RU.md") == COST_PROTO
    inputs = read(HERE/"inputs.json.gz")
    tasks = inputs["tasks"]
    size_file = HERE/"candidate-bytes.json.gz"
    if args.rehydrate or not args.verify:
        assert digest(args.archive) == inputs["archive_sha"]
        sizes = dimensions(args.archive, tasks)
        if args.verify:
            assert read(size_file) == sizes
        else:
            write(size_file, sizes)
    sizes = read(size_file)
    predictions = {}
    identity = {arm: list(range(1, 21)) for arm in ARMS}
    for q, task in tasks.items():
        predictions[q] = {m: identity if "disabled" in task else rerank(task, m, sizes[task["base"]])
                          for m in RETRIEVERS}
    path = HERE/"cost-ranked-indices.json.gz"
    if args.verify:
        assert read(path) == predictions
    else:
        write(path, predictions)
    seal = {p: digest(HERE/p) for p in ("COST_PROTOCOL_RU.md", "inputs.json.gz", "cost_rank.py",
                                         size_file.name, path.name)}
    if args.verify:
        assert read(HERE/"cost-seal.json") == seal
    else:
        write(HERE/"cost-seal.json", seal)
    print("Sealed", len(predictions), "x 3 x 5 price-aware orders and controls.")


if __name__ == "__main__":
    main()
