"""Independent replay of five exact rankers and native metric arithmetic from compact public evidence."""
from collections import Counter
import argparse
from fractions import Fraction
from math import lcm
from statistics import mean
from prepare import HERE, read, write

UNIT = lcm(*range(1,20))


def rank_again(row, mode):
    candidates = row["paths"]
    allowed = [i for i,p in enumerate(candidates) if p not in row["anchors"]]
    votes = {i:0 for i in allowed}
    for path, slots in zip(row["anchors"], row["events"], strict=True):
        widths = [v[1]-1 for v in slots]
        if mode == "rotated":
            widths = widths[1:]+widths[:1]
        for j, (rev, size, visible) in enumerate(slots):
            if mode == "native" or (mode == "recent_one" and j > 0):
                continue
            add = UNIT if mode == "count" else UNIT // widths[j]
            for i in visible:
                votes[i] += add
    positive = sorted((v for v in votes.values() if v),reverse=True)
    fused = {}
    for i, v in votes.items():
        h = positive.index(v)+1 if v else None
        fused[i] = Fraction(1,9+i) + (Fraction(1,8+h) if h else 0)
    out = list(range(20))
    for slot, i in zip(allowed,sorted(allowed,key=lambda k:(-fused[k],k)),strict=True):
        out[slot] = i
    return out


def audit():
    tasks,ranks,labels,individual,analyses = [read(HERE/p) for p in ("inputs.json.gz","ranks.json.gz","labels.json.gz","graded.json.gz","results.json.gz")]
    assert tasks.keys() == ranks.keys() == individual.keys() == labels["observations"].keys()
    count = 0
    values = {}
    for q in tasks:
        obs = labels["observations"][q]
        for m, order in ranks[q].items():
            if m != "age":
                assert rank_again(tasks[q],m) == order
                count += 1
            by_position = {file:place for place,file in enumerate(order,1)}
            gold_positions = [by_position[i] for i in obs["inside"]]
            all_positions = gold_positions + ([obs["tail"]] if obs["tail"] else [])
            for k in (1,5,10,20):
                expected = Fraction(sum(p<=k for p in gold_positions),obs["gold_size"])
                assert float(expected) == individual[q][m][f"Recall@{k}"]
            assert individual[q][m]["MRR"] == (1/min(all_positions) if all_positions else 0)
            assert individual[q][m]["Hit@5"] == any(p<=5 for p in gold_positions)
        values[q] = individual[q]["fanout"]["Recall@5"]-individual[q]["native"]["Recall@5"]
    loo = {}
    for repo in sorted({v["repo"] for v in tasks.values()}):
        loo[repo] = mean(d for q,d in values.items() if tasks[q]["repo"] != repo)
    repos = {g:r["comparisons"]["fanout-native"] for g,r in analyses.items() if g.startswith("repo:")}
    signs = Counter("positive" if v["delta"] > 0 else "negative" if v["delta"] < 0 else "zero" for v in repos.values())
    extra = read(HERE/"extra-history.json.gz")
    receipts = read(HERE/"acquisition.json")
    assert set(extra) == set(receipts)
    assert all(v["result"] == "ok" for v in receipts.values())
    steps = Counter(str(len(r["history"])) for r in extra.values())
    return dict(exact_rank_tables=count, metric_checks=len(ranks)*6*6, primary_project_signs=dict(signs), leave_one_project_out=loo,
                distinct_anchored_bases=len({(v["repo"],v["base"]) for v in tasks.values() if v["anchors"]}),
                new_bases=len(extra),new_repositories=len({r["repo"] for r in receipts.values()}),prefix_lengths=dict(steps),
                local_git_seconds=round(sum(r["seconds"] for r in receipts.values()),3),
                max_bare_directory_bytes=max(r["bare_directory_bytes"] for r in receipts.values()),
                sum_directory_growth_bytes=sum(r["bare_directory_byte_delta"] for r in receipts.values()))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    res=audit()
    if args.verify:
        assert res==read(HERE/"audit.json")
    else:
        write(HERE/"audit.json",res)
    print(res)
