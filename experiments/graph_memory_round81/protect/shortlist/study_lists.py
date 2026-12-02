"""Exhaustive per-mask validation, coverage optimization, and frozen bootstrap analysis."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from statistics import mean
import sys

from shortlist import requirements, simplify, fractional_certificate, literal_lists, robust_masks
from cover import cost, protects, solve
import study as parent

HERE = Path(__file__).resolve().parent


def evaluate(case):
    worlds = literal_lists(case)
    out = dict(worlds=len(worlds), paths=list(worlds[-1]))
    for kind in ("set", "ordered"):
        ordered = kind == "ordered"
        top, prices, fixed_price, rules = requirements(case, ordered)
        assert tuple(top) == worlds[-1]
        unique_rules, ndistinct = simplify(rules)
        matches, gold = robust_masks(worlds, ordered)
        assert gold == [protects(m, rules) for m in range(len(worlds))]
        assert gold == [protects(m, unique_rules) for m in range(len(worlds))]
        valid = [m for m, good in enumerate(gold) if good]
        raw_solution = solve(prices, rules)
        opt = solve(prices, unique_rules)
        p = cost(opt["exact"], prices)
        heuristic = min(cost(raw_solution[k], prices) for k in ("forward","backwards"))
        certified = fractional_certificate(heuristic, prices, unique_rules)
        assert p == min(cost(m, prices) for m in valid) == cost(raw_solution["exact"], prices)
        assert not certified or p == heuristic
        assert all(gold[sol[k]] for sol in (opt,raw_solution) for k in ("forward","backwards","exact"))
        out[kind] = dict(minimum=p, mask=opt["exact"], checked_masks=len(valid),
                         constraints=len(rules), distinct=ndistinct, reduced=len(unique_rules),
                         certified=certified, greedy=heuristic, raw_nodes=raw_solution["nodes"],
                         reduced_nodes=opt["nodes"], false_nominal=sum(matches)-sum(gold))
    out["prices"] = prices
    out["fixed"] = fixed_price
    assert out["ordered"]["minimum"] >= out["set"]["minimum"]
    return out


def fixtures():
    random = Random(811212)
    for _ in range(130):
        events, groups = [], []
        for i in range(random.randint(1, 8)):
            width = random.randint(1, 5)
            events.append((width, random.sample(range(7), width)))
            if i == 0 or random.random() < 0.62:
                groups.append(0)
            groups[-1] |= 1 << i
        evaluate((events, groups[-1], groups[:-1]))
    # With all optional sources dropped, two of the three expected results vanish.
    r = evaluate(([(1,[4]),(1,[5]),(1,[6])],4,[1,2]))
    assert r["set"]["mask"] == 3 and r["ordered"]["minimum"] == 2


def summarize(rows):
    panels = defaultdict(list)
    for row in rows.values():
        panels[row["panel"]].append(row)
    results = {}
    for name,panel in panels.items():
        cnt = Counter()
        tasks = defaultdict(list)
        for row in panel:
            a,b = row["set"],row["ordered"]
            d = b["minimum"] - a["minimum"]
            tasks[row["task"]].append(d)
            cnt.update(dict(windows=1, fixed=row["fixed"],optional=sum(row["prices"]),
                            worlds=row["worlds"], strict=d>0))
            for kind in ("set","ordered"):
                p = row[kind]
                for key in ("minimum","greedy","constraints","distinct","reduced","false_nominal","raw_nodes","reduced_nodes"):
                    cnt[kind+"_"+key] += p[key]
                cnt[kind+"_positive"] += (p["minimum"]>0)
                cnt[kind+"_cert_positive"] += bool(p["minimum"] and p["certified"])
                cnt[kind+"_exact_wins"] += p["minimum"] < p["greedy"]
        ds = [mean(v) for _,v in sorted(tasks.items())]
        rng = Random(811211)
        boots = sorted(sum(rng.choices(ds,k=len(ds))) / len(ds) for _ in range(10000))
        results[name] = dict(tasks=len(ds), improved_tasks=sum(x>0 for x in ds), counts=dict(cnt),
                             ordered_minus_set=mean(ds), ci=[parent.quantile(boots,.025),parent.quantile(boots,.975)])
    return results


def main(verify):
    fixtures()
    rows = {k:dict(panel=p, task=t, **evaluate(c)) for k,p,t,c in parent.inputs()}
    result = summarize(rows)
    parent.store("shortlist/answers.json.gz", rows, verify)
    parent.store("shortlist/results.json", result, verify)
    for k,v in result.items():
        print(k,v)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    main(cli.parse_args().verify)
