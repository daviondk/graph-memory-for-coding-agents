"""After the published prediction seal, project all released relationships into the static 300."""
import csv
import random
from collections import defaultdict
from statistics import mean
from common import ARCHIVE, DATA, EXP, FIELDS, HERE, OLD, pins, read, save, sha


def export():
    import polars as pl
    rfile = DATA / "SWEContextBench_Relationship.parquet"
    expected = read(OLD / "source.json")["official_tables"][rfile.name]
    assert sha(rfile.read_bytes()) == expected
    mapping = {r["instance_id"]: r["trace_key"] for r in csv.DictReader((ARCHIVE / "evaluation_library.csv").read_text(encoding="utf-8-sig").splitlines())}
    related = defaultdict(set)
    first = {}
    for task, doc in pl.read_parquet(rfile, columns=["related_instance_id","experience_instance_id"]).iter_rows():
        related[task].add(doc)
        first.setdefault(task, doc)
    labels = {r["target"]: dict(positive=sorted(mapping[d] for d in related[r["target"]] if d in mapping),
                                first=mapping.get(first.get(r["target"])), relations=len(related[r["target"]]))
              for r in read(HERE / "predictions.json.gz")}
    save(HERE / "labels.json.gz", {"relationship_sha256": expected,"targets": labels})
    return labels


def paired(values, repos):
    blocks = defaultdict(list)
    for r,v in zip(repos,values):
        blocks[r].append(v)
    means = [(len(g),sum(g)) for _,g in sorted(blocks.items())]
    rng = random.Random(71043)
    samples = []
    for _ in range(10000):
        draw = rng.choices(means, k=len(means))
        samples.append(sum(v for _,v in draw)/sum(n for n,_ in draw))
    samples.sort()
    def quant(p):
        h = (len(samples)-1) * p
        i = int(h)
        return samples[i] + (h-i)*(samples[i+1]-samples[i])
    return {"delta":mean(values), "ci":[quant(.025),quant(.975)],
            "wins":sum(v>0 for v in values),"losses":sum(v<0 for v in values),"ties":values.count(0)}


def summarize(rows, labels, aux, archived):
    rr = {}
    first_rr = {}
    repos = [r["repo"] for r in rows]
    metrics, comparisons, hit_ci = {}, {}, {}
    for r in rows:
        t = r["target"]
        arms = dict(r["arms"])
        arms.update({k:v for k,v in archived[t]["ranks"].items() if k != "fusion"})
        pos = set(labels[t]["positive"])
        rr[t] = {k:next((i for i,d in enumerate(v[:10],1) if d in pos),0) for k,v in arms.items()}
        first_rr[t] = {k:labels[t]["first"] == v[0] for k,v in arms.items()}
    for arm in next(iter(rr.values())):
        ranks = [r[arm] for r in rr.values()]
        metrics[arm] = {"hit1":ranks.count(1), "hit3":sum(0<x<=3 for x in ranks), "hit5":sum(0<x<=5 for x in ranks),
                        "mrr10":mean(1/r if r else 0 for r in ranks), "first_relation_hit1":sum(v[arm] for v in first_rr.values())}
    for base in ["fusion","qwen"]:
        if base not in metrics:
            continue
        arm = base + "_linked"
        for comp in [base, *(base + "_" + f for f in FIELDS if f != "linked")]:
            a = [r[arm] for r in rr.values()]
            b = [r[comp] for r in rr.values()]
            d = [int(x == 1) - int(y == 1) for x,y in zip(a,b)]
            comparisons[arm + "-" + comp] = paired(d, repos)
            comparisons[arm + "-" + comp]["changed_top1"] = sum(r["arms"][arm][0] != r["arms"][comp][0] for r in rows)
    top1_earlier = {}
    if rows[0]["panel"] == "lite":
        for arm in rows[0]["arms"]:
            top = [(aux[r["target"]]["earlier"][r["arms"][arm][0]], rr[r["target"]][arm]) for r in rows]
            top1_earlier[arm] = [sum(e for e,_ in top),sum(e and a == 1 for e,a in top)]
    return dict(n=len(rows), repos=len(set(repos)), allowed=sum(aux[r["target"]]["allowed"] for r in rows),
                has_positive=sum(bool(labels[r["target"]]["positive"]) for r in rows),
                has_one_of_ten=sum(bool(r["fusion"]) for r in rr.values()),
                multiple_eligible=sum(len(labels[r["target"]]["positive"])>1 for r in rows),
                any_evidence={f:sum(any(v[f] for v in r["scores"].values()) for r in rows) for f in FIELDS},
                unique_evidence={f:sum(usable(r["scores"], f) for r in rows) for f in FIELDS},
                top1_earlier_and_earlier_correct=top1_earlier,metrics=metrics,paired=comparisons),rr


def usable(scores, field):
    vals = [v[field] for v in scores.values()]
    return max(vals)>0 and vals.count(max(vals))==1


def main():
    seal = read(HERE / "prediction-seal.json")
    assert pins(seal) == seal
    labels = export()
    proj = {r["target"]:r for r in read(HERE / "projection.json.gz")}
    arch = {r["task"]:r for r in read(OLD / "inputs.json.gz")}
    pred = read(HERE / "predictions.json.gz")
    report = {}
    allr = {}
    for p in ["lite","extension"]:
        report[p], ranks = summarize([r for r in pred if r["panel"] == p], labels, proj, arch)
        allr.update(ranks)
    save(HERE / "results.json", report)
    save(HERE / "per-target.json.gz", allr)


if __name__ == "__main__":
    main()
