"""Grade sealed predictions and bootstrap by jointly resampling repository clusters."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
import random
from statistics import mean
import tarfile
from transfer import (
    ARCHIVE, ARCHIVE_HASH, CONTROL, DENSE, DENSE_MODELS, HERE, HOLDOUT, METHODS, PREFIX,
    PROTOCOL, SPARSE, SYSTEMS, digest, read, save,
)
from evaluate import METRICS, OFFICIAL, metric, quant

PAIRS = (("fanout","native"), ("count","native"), ("fanout","count"))


def extract(archive, inputs):
    assert digest(archive) == ARCHIVE_HASH
    labels = {}
    agreement = {}
    with tarfile.open(archive, "r|zst") as tar:
        for member in tar:
            name = member.name.removeprefix("./")
            if not (name.startswith(PREFIX) and name.endswith("_details.jsonl")):
                continue
            model = name.removeprefix(PREFIX).removesuffix("_details.jsonl")
            labels[model] = rows = {}
            for row in map(json.loads, tar.extractfile(member)):
                q = row["sample_id"]
                paths = inputs[model][q]["paths"]
                assert row["top_files"] == paths
                gold = set(row["gold_files"])
                assert len(gold) == len(row["gold_files"]) > 0
                assert agreement.setdefault(q,gold) == gold
                positions = row["gold_ranks"]
                assert set(positions) <= gold
                for p in gold:
                    if p in paths:
                        assert positions[p] == 1 + paths.index(p)
                    elif p in positions:
                        assert positions[p] > 20
                rows[q] = dict(gold_size=len(gold), inside=[i for i,p in enumerate(paths) if p in gold],
                               tail=min((r for p,r in positions.items() if p not in paths),default=None),
                               official={k:row["metrics"][k] for k in OFFICIAL})
    assert set(labels) == set(SYSTEMS)
    assert all(r.keys()==inputs[m].keys() for m,r in labels.items())
    assert labels[CONTROL] == read(DENSE / "labels.json.gz")["observations"]
    return labels


def paired(ids, systems, inputs, ranks, graded):
    groups = defaultdict(list)
    for q in ids:
        groups[inputs[CONTROL][q]["repo"]].append(q)
    result = {}
    for a,b in PAIRS:
        effects = {q: mean(graded[m][q][a]["Recall@5"]-graded[m][q][b]["Recall@5"]
                           for m in systems) for q in ids}
        winners = Counter()
        for m in systems:
            for q in ids:
                left,right = ranks[m][q][a][:5], ranks[m][q][b][:5]
                delta = graded[m][q][a]["Recall@5"] - graded[m][q][b]["Recall@5"]
                winners["wins" if delta>0 else "losses" if delta<0 else "ties"] += 1
                winners["changed_top5_set"] += set(left) != set(right)
                winners["changed_top5_order"] += left != right
        ordered = sorted(groups)
        sums = [sum(effects[q] for q in groups[p]) for p in ordered]
        sizes = [len(groups[p]) for p in ordered]
        means = [s/n for s,n in zip(sums,sizes,strict=True)]
        result[a+"-"+b] = dict(query=sum(sums)/sum(sizes),repo=mean(means),
                                by_repo={p:s for p,s in zip(ordered,means,strict=True)},
                                model_query_counts=dict(winners))
    return result


def estimate(ids, systems, inputs, ranks, graded):
    effects = paired(ids,systems,inputs,ranks,graded)
    stats = {m: {k: mean(graded[s][q][m][k] for s in systems for q in ids)
                 for k in METRICS} for m in METHODS}
    return dict(models=list(systems), n=len(ids), stats=stats, effects=effects)


def add_intervals(summaries, inputs):
    """Use exactly the same cluster multiplicities in all three contrasts and all systems."""
    counts = Counter(row["repo"] for row in inputs[CONTROL].values())
    repos = sorted(counts)
    n = len(repos)
    rng = random.Random(63068)
    weights = []
    checksum = sha256()
    for _ in range(10_000):
        indices = rng.choices(range(n), k=n)
        checksum.update(bytes(indices))
        multiplicities = Counter(indices)
        w = tuple(multiplicities.get(i,0) for i in range(n))
        weights.append((w, sum(w[i]*counts[repos[i]] for i in range(n))))
    for group in summaries.values():
        for effect in group["overall"]["effects"].values():
            means = [effect["by_repo"][p] for p in repos]
            totals = [m*counts[p] for m,p in zip(means,repos,strict=True)]
            macro, query = [], []
            for w,size in weights:
                macro.append(sum(x*y for x,y in zip(w,means,strict=True))/n)
                query.append(sum(x*y for x,y in zip(w,totals,strict=True))/size)
            for name, sequence in (("ci_query",query),("ci_repo",macro)):
                sequence.sort()
                effect[name] = [quant(sequence,0.025),quant(sequence,0.975)]
    return dict(repos=repos, n_repos=n, seed=63068, replicates=10000,
                draw_sha256=checksum.hexdigest())


def grade(inputs, ranks, labels):
    graded = {}
    for m in SYSTEMS:
        assert set(labels[m])==set(ranks[m])==set(inputs[m])
        graded[m] = {}
        for q, orders in ranks[m].items():
            assert orders["native"] == list(range(20))
            row = labels[m][q]
            graded[m][q] = {method: metric(perm,row) for method,perm in orders.items()}
            for k in OFFICIAL:
                assert isclose(graded[m][q]["native"][k],row["official"][k],abs_tol=1e-12), (m,q,k)
            for method,perm in orders.items():
                assert sorted(perm)==list(range(20))
                anchor_ids = [i for i,p in enumerate(inputs[m][q]["paths"]) if p in inputs[m][q]["anchors"]]
                assert all(perm[i]==i for i in anchor_ids)
                assert graded[m][q][method]["Recall@20"]==row["official"]["Recall@20"]
    prior = read(DENSE / "graded.json.gz")
    for q, outcomes in graded[CONTROL].items():
        assert all(outcomes[m]==prior[q][m] for m in METHODS)
    authority = read(DENSE / "reference.json")["groups"]
    subsets = {"overall":sorted(inputs[CONTROL])}
    for kind in ("code2test","comment2context","trace2code"):
        subsets[kind] = sorted(q for q,r in inputs[CONTROL].items() if r["kind"]==kind)
    subsets["anchored"] = sorted(q for q,r in inputs[CONTROL].items() if r["anchors"])
    groups = {m:[m] for m in SYSTEMS}
    groups.update(all_six=HOLDOUT,dense_four=DENSE_MODELS,non_dense_two=SPARSE)
    summaries = {g:{k:estimate(ids,models,inputs,ranks,graded) for k,ids in subsets.items()}
                 for g,models in groups.items()}
    for m in SYSTEMS:
        for group, expected in authority[m].items():
            actual=summaries[m][group]["stats"]["native"]
            assert all(isclose(actual[k],expected[k],abs_tol=1e-12) for k in OFFICIAL)
    provenance = add_intervals(summaries,inputs)
    return graded, dict(protocol=PROTOCOL, bootstrap=provenance, summary=summaries,
                        verified_source_metrics=list(OFFICIAL), matched_rows=7*287,
                        matched_author_group_metrics=7*4*len(OFFICIAL))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,default=ARCHIVE)
    parser.add_argument("--extract",action="store_true")
    parser.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    seal = read(HERE / "prediction-seal.json")
    assert seal["protocol"] == PROTOCOL == digest(HERE/"PROTOCOL_RU.md")
    for k,file in (("inputs_sha256","inputs.json.gz"),("ranks_sha256","ranks.json.gz"),
                   ("transfer_sha256","transfer.py")):
        assert digest(HERE/file)==seal[k]
    inputs = read(HERE/"inputs.json.gz")
    if args.extract:
        save("labels.json.gz",extract(args.archive,inputs),args.verify)
    graded,result = grade(inputs,read(HERE/"ranks.json.gz"),read(HERE/"labels.json.gz"))
    save("graded.json.gz",graded,args.verify)
    save("results.json.gz",result,args.verify)
    for k,g in result["summary"].items():
        print(k, *(round(g["overall"]["stats"][m]["Recall@5"]*100,3) for m in METHODS),
              g["overall"]["effects"]["fanout-native"]["ci_query"])


if __name__=="__main__":
    main()
