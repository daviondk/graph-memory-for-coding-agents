"""Score immutable price-aware orders, including depth sensitivity and repository block uncertainty."""
import argparse
from collections import defaultdict
from math import comb
import random
from statistics import fmean

from cost_rank import ARMS
from evaluate import BUDGETS, evaluate
from prepare import HERE, RETRIEVERS, digest, read, write

THRESHOLDS = (1, 32, 128)


def pack(order, observation, budget):
    remaining = budget
    packed = 0
    hits = {t: 0 for t in THRESHOLDS}
    for pos in order:
        if remaining <= 0:
            break
        costs = observation["costs"][pos-1]
        if costs is None:
            continue
        header, body, separator = costs
        if not header + body + separator:
            continue
        packed += 1
        included = max(0, min(body, remaining-header))
        if pos in observation["ranks"] and body:
            for t in THRESHOLDS:
                hits[t] += included >= min(t, body)
        remaining = max(0, remaining-header-body-separator)
    measures = {f"BCY@{budget}:t{t}": h / observation["n_gold"] for t, h in hits.items()}
    measures[f"PackedFiles@{budget}"] = packed
    measures[f"UsedTokens@{budget}"] = budget-remaining
    return measures


def paired(rows, method, other):
    grouped = defaultdict(list)
    for row in rows.values():
        reference = row["scores"][method]
        delta = reference["count_cost"]["BCY@8000:t1"] - reference[other]["BCY@8000:t1"]
        grouped[row["repo"]].append(delta)
    ds = [x for group in grouped.values() for x in group]
    wins, losses = sum(x>0 for x in ds), sum(x<0 for x in ds)
    n = wins + losses
    pvalue = min(1., 2 * sum(comb(n,k) for k in range(min(wins,losses)+1)) / 2**n)
    rng = random.Random(63035)
    projects = sorted(grouped)
    distribution = sorted(fmean(x for p in rng.choices(projects,k=len(projects)) for x in grouped[p])
                          for _ in range(10000))
    return dict(delta=fmean(ds),wins=wins,losses=losses,ties=len(ds)-n,p_sign=pvalue,
                repo_mean=fmean(map(fmean, grouped.values())), ci=[distribution[249],distribution[9749]],
                projects={p:dict(n=len(v),delta=fmean(v)) for p,v in grouped.items()})


def analyze():
    assert all(digest(HERE/name)==s for name,s in read(HERE/"cost-seal.json").items())
    tasks = read(HERE/"inputs.json.gz")["tasks"]
    truth = read(HERE/"evaluation-inputs.json.gz")
    ranks = read(HERE/"cost-ranked-indices.json.gz")
    original = read(HERE/"per-query.json.gz")
    rows = {}
    for q, task in tasks.items():
        scores = {}
        for m in RETRIEVERS:
            arms = {}
            for arm, permutation in ranks[q][m].items():
                record = truth[m][q]
                scored = evaluate(permutation, record)
                metrics = {k:scored[k] for k in ("Recall@5","Recall@20","MRR")}
                for budget in BUDGETS:
                    metrics.update(pack(permutation,record,budget))
                    assert metrics[f"BCY@{budget}:t1"] == scored[f"BCY@{budget}"]
                    if arm in ("base","count"):
                        assert metrics[f"BCY@{budget}:t1"] == original[q]["scores"][m][arm][f"BCY@{budget}"]
                arms[arm] = metrics
            scores[m] = arms
        rows[q] = dict(repo=task["repo"],active="disabled" not in task,scores=scores)
    summary = {}
    for panel, selected in (("all58",rows),("history54",{q:v for q,v in rows.items() if v["active"]})):
        measures = next(iter(selected.values()))["scores"]["lexical"]["base"]
        results = {}
        for m in RETRIEVERS:
            means = {arm:{k:fmean(row["scores"][m][arm][k] for row in selected.values()) for k in measures}
                     for arm in ARMS}
            controls = {arm:paired(selected,m,arm) for arm in ("base_cost","shortest")}
            results[m] = dict(means=means,contrasts=controls)
        summary[panel] = results
    sizes = read(HERE/"candidate-bytes.json.gz")
    candidates = [s for items in sizes.values() for s in items.values()]
    summary["cost_accounting"] = dict(unique_base_path=len(candidates),
        observed=sum(x is not None for x in candidates),
        total_body_bytes=sum(x[0] for x in candidates if x is not None),
        total_price_including_headers=sum(len(("### "+p+"\n").encode())+sum(n)
                                         for sizes_by_path in sizes.values() for p,n in sizes_by_path.items() if n is not None),
        candidate_slots=sum(20*3 for t in tasks.values() if "disabled" not in t))
    return rows, summary


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    args = p.parse_args()
    rows, outcome = analyze()
    for name,obj in (("cost-per-query.json.gz",rows),("cost-results.json",outcome)):
        if args.verify:
            assert read(HERE/name)==obj
        else:
            write(HERE/name,obj)
    print("Validated paired contrasts and token-prefix outcomes.")
