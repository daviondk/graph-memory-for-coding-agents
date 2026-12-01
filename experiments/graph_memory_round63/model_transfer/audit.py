"""Independently replay each ranking from path-level Git history, and check cluster estimates."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
from math import floor, ceil, isclose, lcm
import random
from statistics import mean
from transfer import CONTROL, DENSE, HERE, HOLDOUT, METHODS, SYSTEMS, prepare, read, save

DENOMINATOR = lcm(*range(1,20))


def reference(row, history):
    paths = row["paths"]
    anchors = set(row["anchors"])
    count = Counter()
    fanout = Counter()
    if anchors and row["base"] in history:
        source = history[row["base"]]["history"]
        assert source[0][0] == row["base"] and len(source) <= 64
        for anchor in anchors:
            eligible = [r for r in source if 2 <= r[1] <= 20 and anchor in r[2]][:8]
            for _, size, files in eligible:
                for p in set(paths).intersection(files).difference(anchors):
                    count[p] += 1
                    fanout[p] += DENOMINATOR//(size-1)
    ordered = {"native":list(range(len(paths)))}
    for method,scores in (("count",count),("fanout",fanout)):
        original = [p for p in paths if p not in anchors]
        priority = {}
        for p in original:
            rank = paths.index(p)+1
            base = Fraction(1,8+rank)
            if scores[p]:
                ahead = sum(s>scores[p] for s in scores.values())
                base += Fraction(1,9+ahead)
            priority[p]=base
        movable=iter(sorted(original,key=lambda p:(-priority[p],paths.index(p))))
        ordered[method]=[paths.index(p if p in anchors else next(movable)) for p in paths]
    return ordered


def outcomes(order,observation):
    pos = sorted(order.index(g)+1 for g in observation["inside"])
    gold = observation["gold_size"]
    first = min(pos,default=observation["tail"])
    return {**{f"Recall@{k}":len([r for r in pos if r<=k])/gold for k in (1,5,10,20)},
            "Hit@5":float(any(r<=5 for r in pos)), "MRR":1/first if first else 0}


def interval(values):
    seq = sorted(values)
    result = []
    for p in (.025,.975):
        idx = p*(len(seq)-1)
        result.append((1-(idx%1))*seq[floor(idx)] + (idx%1)*seq[ceil(idx)])
    return result


def estimate(deltas,repo_map,draws):
    projects = sorted(set(repo_map.values()))
    per = {p: [v for q,v in deltas.items() if repo_map[q]==p] for p in projects}
    sums = [sum(per[p]) for p in projects]
    means = [mean(per[p]) for p in projects]
    sizes = [len(per[p]) for p in projects]
    queries = []
    repos = []
    for draw in draws:
        queries.append(sum(sums[i] for i in draw)/sum(sizes[i] for i in draw))
        repos.append(mean(means[i] for i in draw))
    return dict(query=mean(deltas.values()),repo=mean(means),ci_query=interval(queries),ci_repo=interval(repos))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    inputs = read(HERE/"inputs.json.gz")
    ranks = read(HERE/"ranks.json.gz")
    labels = read(HERE/"labels.json.gz")
    graded = read(HERE/"graded.json.gz")
    results = read(HERE/"results.json.gz")
    history = read(prepare.R55/"history.json.gz")
    for more in (read(prepare.R56/"histories.json.gz"), read(DENSE/"extra-history.json.gz")):
        for b,row in more.items():
            assert history.setdefault(b,row)==row
    for m in SYSTEMS:
        for q,row in inputs[m].items():
            ref = reference(row,history)
            assert ref == ranks[m][q]
            assert all(outcomes(lst,labels[m][q])==graded[m][q][k] for k,lst in ref.items())
    repo_map = {q:r["repo"] for q,r in inputs[CONTROL].items()}
    projects = sorted(set(repo_map.values()))
    rng = random.Random(63068)
    draws = [rng.choices(range(len(projects)),k=len(projects)) for _ in range(10000)]
    checksum = sha256(b"".join(bytes(draw) for draw in draws)).hexdigest()
    assert checksum == results["bootstrap"]["draw_sha256"]
    verified = {}
    for a,b in (("fanout","native"),("count","native"),("fanout","count")):
        diffs = {q:mean(graded[m][q][a]["Recall@5"]-graded[m][q][b]["Recall@5"] for m in HOLDOUT)
                 for q in repo_map}
        label = f"{a}-{b}"
        verified[label]=calc=estimate(diffs,repo_map,draws)
        expected = results["summary"]["all_six"]["overall"]["effects"][label]
        for k in ("query","repo"):
            assert isclose(calc[k],expected[k],abs_tol=1e-12)
            assert all(isclose(v,w,abs_tol=1e-12) for v,w in zip(calc["ci_"+k],expected["ci_"+k],strict=True))
    best_official=max(SYSTEMS,key=lambda m:mean(v["native"]["Recall@5"] for v in graded[m].values()))
    best_combo=max(HOLDOUT,key=lambda m:mean(v["fanout"]["Recall@5"] for v in graded[m].values()))
    differences = {q:graded[best_combo][q]["fanout"]["Recall@5"]-
                     graded[best_official][q]["native"]["Recall@5"] for q in repo_map}
    exploratory=estimate(differences,repo_map,draws)
    exploratory.update(selected_after_ranking=True,method=best_combo,baseline=best_official)
    receipt=dict(model_query_rows=len(repo_map)*len(SYSTEMS),
                 reproduced_rank_lists=len(repo_map)*len(SYSTEMS)*len(METHODS),
                 reproduced_metric_values=len(repo_map)*len(SYSTEMS)*len(METHODS)*6,
                 cluster_draw_sha256=checksum,primary_contrasts=verified,
                 descriptive_highest_vs_official=exploratory)
    save("audit.json",receipt,args.verify)
    print("PASS:",receipt["reproduced_rank_lists"],"independent rankings;",exploratory)


if __name__=="__main__":
    main()
