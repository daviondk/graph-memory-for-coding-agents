"""Grade sealed rankings with the native file labels, verifying author metrics item by item."""
import argparse
from collections import Counter, defaultdict
from math import ceil, floor, isclose
import random
from statistics import mean
import json
import tarfile
from pathlib import Path
from prepare import ARCHIVE, ARCHIVE_HASH, DETAILS, HERE, PROTOCOL_HASH, digest, read, write
from rank import METHODS

OFFICIAL = ("Recall@5", "Recall@10", "Recall@20", "MRR")
METRICS = ("Recall@1", "Recall@5", "Recall@10", "Recall@20", "Hit@5", "MRR")


def extract(archive, inputs):
    assert digest(archive) == ARCHIVE_HASH
    observations = {}
    author = {}
    with tarfile.open(archive, "r|zst") as tar:
        for member in tar:
            name = member.name.removeprefix("./")
            if name == DETAILS:
                for r in map(json.loads, tar.extractfile(member)):
                    q = r["sample_id"]
                    original = inputs[q]["paths"]
                    assert original == r["top_files"]
                    gold = set(r["gold_files"])
                    ranks = r["gold_ranks"]
                    assert len(gold) == len(r["gold_files"]) > 0 and set(ranks) <= gold
                    for p in gold:
                        if p in original:
                            assert ranks[p] == 1 + original.index(p)
                        elif p in ranks:
                            assert ranks[p] > 20
                    observations[q] = dict(gold_size=len(gold), inside=[i for i,p in enumerate(original) if p in gold],
                                           tail=min((ranks[p] for p in ranks if p not in original), default=None),
                                           official={k:r["metrics"][k] for k in OFFICIAL})
            if name == DETAILS.replace("_details.jsonl", "_summary.json"):
                s = json.load(tar.extractfile(member))
                assert s["evaluated"] == 287 and s["model"].split("/")[-1] == "Qwen3-Embedding-8B"
                author = {group:{k:vals[k] for k in OFFICIAL} for group,vals in s["metrics"].items()}
    assert set(observations) == set(inputs) and set(author) == {"code2test","comment2context","trace2code","overall"}
    return dict(observations=observations, author=author)


def metric(order, row):
    relevant = set(row["inside"])
    places = [i+1 for i, index in enumerate(order) if index in relevant]
    out = {f"Recall@{k}":sum(place<=k for place in places)/row["gold_size"] for k in (1,5,10,20)}
    first = places[0] if places else row["tail"]
    return {**out, "Hit@5":float(bool(places and places[0]<=5)), "MRR":1/first if first else 0}


def quant(vals, p):
    x = p*(len(vals)-1)
    return vals[floor(x)] + (x-floor(x))*(vals[ceil(x)]-vals[floor(x)])


def pair(ids, inputs, ranks, graded, a, b, intervals=False):
    by_repo = defaultdict(list)
    differences = []
    top_order = top_set = top_five_order = 0
    for q in ids:
        delta = graded[q][a]["Recall@5"]-graded[q][b]["Recall@5"]
        differences.append(delta)
        by_repo[inputs[q]["repo"]].append(delta)
        left,right = ranks[q][a], ranks[q][b]
        top_order += left != right
        top_five_order += left[:5] != right[:5]
        top_set += set(left[:5]) != set(right[:5])
    out = dict(n=len(ids), projects=len(by_repo), delta=mean(differences), project_macro=mean(map(mean,by_repo.values())),
               wins=sum(d>0 for d in differences), losses=sum(d<0 for d in differences), ties=differences.count(0),
               changed_order=top_order, changed_top5_order=top_five_order, changed_top5_set=top_set)
    if intervals:
        rng = random.Random(63068)
        pairs = [(sum(by_repo[p]),len(by_repo[p])) for p in sorted(by_repo)]
        sampled = []
        for _ in range(10000):
            draw = rng.choices(pairs, k=len(pairs))
            sampled.append(sum(d[0] for d in draw)/sum(d[1] for d in draw))
        sampled.sort()
        out["cluster_interval"] = [quant(sampled,0.025), quant(sampled,0.975)]
    return out


def evaluate(inputs, ranks, labels):
    graded = {}
    authority = labels["author"]
    obs = labels["observations"]
    assert inputs.keys() == ranks.keys() == obs.keys()
    for q, orders in ranks.items():
        assert orders["native"] == list(range(20))
        graded[q] = {m:metric(orders[m], obs[q]) for m in METHODS}
        for k in OFFICIAL:
            assert isclose(graded[q]["native"][k],obs[q]["official"][k],abs_tol=1e-12),(q,k)
        for m in METHODS:
            assert graded[q][m]["Recall@20"] == obs[q]["official"]["Recall@20"]
    groups = {"overall":sorted(inputs), "anchored":sorted(q for q,r in inputs.items() if r["anchors"])}
    for kind in ("code2test", "comment2context", "trace2code"):
        groups[kind]=sorted(q for q,r in inputs.items() if r["kind"]==kind)
    for name in sorted({r["repo"] for r in inputs.values()}):
        groups["repo:"+name]=sorted(q for q,r in inputs.items() if r["repo"]==name)
    output = {}
    for group, ids in groups.items():
        stats = {m:{k:mean(graded[q][m][k] for q in ids) for k in METRICS} for m in METHODS}
        if group in authority:
            for k in OFFICIAL:
                assert isclose(stats["native"][k],authority[group][k],abs_tol=1e-12),(group,k)
        coverage = Counter()
        for q in ids:
            row = inputs[q]
            coverage[row["status"]] += 1
            if any(row["events"]):
                coverage["positive_anchor_events"] += 1
            if any(indices for slots in row["events"] for _,_,indices in slots):
                coverage["positive_candidate_signal"] += 1
        comparisons = {}
        for a,b in (("fanout","native"),("fanout","count"),("fanout","rotated"),("fanout","recent_one"),("fanout","age"),("count","native")):
            comparisons[a+"-"+b] = pair(ids,inputs,ranks,graded,a,b,group=="overall" and b in ("native","count"))
        output[group] = dict(n=len(ids),coverage=dict(coverage),stats=stats,comparisons=comparisons)
    return output, graded


if __name__=="__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--archive", type=Path, default=ARCHIVE)
    cli.add_argument("--extract", action="store_true", help="Extract compact relevance and official metrics after sealing forecasts")
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    seal = read(HERE/"prediction-seal.json")
    assert seal["protocol"] == PROTOCOL_HASH == digest(HERE/"PROTOCOL_RU.md")
    for k,file in (("inputs","inputs.json.gz"),("ranks","ranks.json.gz"),("code","rank.py")):
        assert digest(HERE/file) == seal[k]
    inputs = read(HERE/"inputs.json.gz")
    ranks = read(HERE/"ranks.json.gz")
    if args.extract:
        result = extract(args.archive, inputs)
        if args.verify:
            assert result == read(HERE/"labels.json.gz")
        else:
            write(HERE/"labels.json.gz", result)
    output, graded = evaluate(inputs,ranks,read(HERE/"labels.json.gz"))
    for name, result in (("results.json.gz", output),("graded.json.gz", graded)):
        if args.verify:
            assert read(HERE/name) == result
        else:
            write(HERE/name, result)
    for g in ("overall","anchored","code2test","comment2context","trace2code"):
        r=output[g]
        print(g, dict(r["coverage"]), {m:round(v["Recall@5"],6) for m,v in r["stats"].items()},r["comparisons"]["fanout-native"])
