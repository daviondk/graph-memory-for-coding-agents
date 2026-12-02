"""Join official relationships with sealed ranks, then compute paired effects by repository."""
import csv
import gzip
import json
import random
from collections import Counter, defaultdict
from statistics import mean

from common import DATA, EXP, FIELDS, HERE, SWE, TIME, hashes, read, save, sha


def export_labels(rows):
    import polars as pl
    dataset = DATA / "SWEContextBench_Relationship.parquet"
    pin = read(EXP / "graph_memory_round60/benchmark/source.json")["official_tables"][dataset.name]
    assert sha(dataset.read_bytes()) == pin
    mapping = {r["instance_id"]: r["trace_key"] for r in csv.DictReader((SWE / "evaluation_library.csv").read_text(encoding="utf-8-sig").splitlines())}
    positives = defaultdict(set)
    for target, doc in pl.read_parquet(dataset, columns=["related_instance_id", "experience_instance_id"]).iter_rows():
        positives[target].add(doc)
    times = {}
    with gzip.open(TIME / "blind_ranks.jsonl.gz", "rt", encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            if row["scope"] == "repo_time":
                times[row["target"]] = set(row["ranks"]["separate"])
    projected = {}
    for row in rows:
        t = row["target"]
        assert positives[t]
        if row["panel"] == "lite":
            eligible = [mapping[d] for d in positives[t] if d in mapping]
        else:
            eligible = list(positives[t] & times[t])
        projected[t] = dict(eligible=sorted(eligible), official_links=len(positives[t]))
    save(HERE / "labels.json.gz", {"relationship_sha256": pin, "targets": projected})


def paired(deltas, groups):
    by_repo = defaultdict(list)
    for repo, d in zip(groups, deltas):
        by_repo[repo].append(d)
    blocks = [(len(v), sum(v)) for _, v in sorted(by_repo.items())]
    rng = random.Random(700401)
    samples = []
    for _ in range(10000):
        chosen = rng.choices(blocks, k=len(blocks))
        samples.append(sum(s for n, s in chosen) / sum(n for n, s in chosen))
    samples.sort()
    def percentile(p):
        ix = (len(samples) - 1) * p
        i = int(ix)
        return samples[i] + (ix - i) * (samples[min(i + 1, len(samples) - 1)] - samples[i])
    return {"delta": mean(deltas), "ci": [percentile(.025), percentile(.975)], "win": sum(d > 0 for d in deltas),
            "lose": sum(d < 0 for d in deltas), "tie": deltas.count(0)}


def summarize(rows, inputs, labels):
    def ranks(row):
        y = set(labels[row["target"]]["eligible"])
        return {k: next((i for i, c in enumerate(v[:10], 1) if c in y), 0) for k, v in row["arms"].items()}
    item = [ranks(r) for r in rows]
    metrics = {}
    earlier, earlier_correct = Counter(), Counter()
    for arm in item[0]:
        pos = [r[arm] for r in item]
        metrics[arm] = {"hit1": pos.count(1), "hit3": sum(0 < i <= 3 for i in pos), "hit5": sum(0 < i <= 5 for i in pos), "mrr": mean(1 / i if i else 0 for i in pos)}
        if arm in ("base", *FIELDS, "reader", *("reader_" + f for f in FIELDS)) and rows[0]["panel"] == "lite":
            for j, r in enumerate(rows):
                old = inputs[r["target"]]["earlier"][r["arms"][arm][0]]
                earlier[arm] += old
                earlier_correct[arm] += old and pos[j] == 1
    contrasts = [(a, b) for a, b in (("positive","unsigned"),("positive","base"),("positive","placebo"),("positive","negative"),("unsigned","base"),
                                       ("reader_positive","reader"),("reader_positive","reader_unsigned"),("positive","reader")) if a in metrics and b in metrics]
    pairs = {a + "-" + b: paired([int(v[a] == 1) - int(v[b] == 1) for v in item], [x["repo"] for x in rows]) for a, b in contrasts}
    supported, changed = {}, {}
    for arm in FIELDS:
        supported[arm] = sum(any(v[arm] for v in inputs[r["target"]]["scores"].values()) for r in rows)
        changed[arm] = sum(r["arms"][arm][:1] != r["arms"]["base"][:1] for r in rows)
    return dict(n=len(rows), repos=len({r["repo"] for r in rows}), safe_query=sum(inputs[r["target"]]["allowed"] for r in rows),
                available=sum(bool(labels[r["target"]]["eligible"]) for r in rows), shortlist_has_gold=sum(0 < v["base"] <= 10 for v in item),
                hit1_previously_merged=dict(earlier_correct), previously_merged_top1=dict(earlier), supported=supported, changed_top1=changed,
                metrics=metrics, pairs=pairs)


if __name__ == "__main__":
    seal = read(HERE / "prediction-seal.json")
    assert hashes(seal) == seal
    rows = read(HERE / "predictions.json.gz")
    inputs = {r["target"]: r for r in read(HERE / "overlaps.json.gz")}
    if not (HERE / "labels.json.gz").is_file():
        export_labels(rows)
    labels = read(HERE / "labels.json.gz")["targets"]
    results = {p: summarize([r for r in rows if r["panel"] == p], inputs, labels) for p in ("lite","earlier_prs")}
    save(HERE / "results.json", results)
