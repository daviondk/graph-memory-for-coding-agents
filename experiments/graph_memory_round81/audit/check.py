"""Reproduce the independent edge-case audit from frozen inputs using only the standard library."""
import argparse
from collections import Counter
from fractions import Fraction
import gzip
import json
from math import lcm
from pathlib import Path
from random import Random
import sys

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
sys.path[:0] = [str(ROUND / name) for name in
                ("protect/shortlist", "protect", "append/clock", "append/blocks", "append")]
from cover import compile_cover, cost, protects, solve
from shortlist import fractional_certificate, requirements, simplify
from study import inputs
from predict import METHODS, query as read_header, totals, transitions, write_summary
from predict_clock import decision
from pages import Input, encode, query as read_pages

PROTECT_SEED = 88228101
APPEND_SEED = 88228102


def read(name):
    with gzip.open(ROUND / name, "rt", encoding="utf-8") as f:
        return json.load(f)


def rank(rows):
    """Independent sort, using scaled integer votes and the original position of each occurrence."""
    denom = lcm(*(width for _, (width, paths) in rows))
    scores, last = Counter(), {}
    for event, (width, paths) in rows:
        for pos, path in enumerate(paths):
            scores[path] += denom // width
            last[path] = max(last.get(path, (-1, 0)), (event, -pos))
    return tuple(sorted(scores, key=lambda p: (scores[p], last[p]), reverse=True)[:3])


def enumerate_worlds(case):
    events, fixed, groups = case
    worlds = []
    for mask in range(1 << len(groups)):
        live = fixed
        for g, group in enumerate(groups):
            if mask & (1 << g):
                live |= group
        worlds.append(rank([(i,e) for i,e in enumerate(events) if live & (1 << i)]))
    return worlds


def valid_masks(worlds, contract):
    def signature(top):
        if contract == "leader":
            return top[0]
        return frozenset(top) if contract == "set" else top
    reference = signature(worlds[-1])
    failing = [m for m, result in enumerate(worlds) if signature(result) != reference]
    return [p for p in range(len(worlds)) if all(p & m != p for m in failing)]


def generated_protection():
    rng = Random(PROTECT_SEED)
    stats = Counter()
    for _ in range(1250):
        n_groups = rng.randrange(1,6)
        n_events = rng.randrange(n_groups+1,n_groups+6)
        labels = list(range(-1,n_groups))
        owners = labels + rng.choices(labels,k=n_events-n_groups-1)
        rng.shuffle(owners)
        masks = [sum(1 << i for i,g in enumerate(owners) if g == label) for label in labels]
        events = []
        for _ in range(n_events):
            count = rng.randrange(1,6)
            width = count + rng.randrange(3)
            events.append((width,rng.sample(range(8),count)))
        case = (events,masks[0],masks[1:])
        worlds = enumerate_worlds(case)
        _,prices,_,leader_rules = compile_cover(*case)
        for contract in ("leader","set","ordered"):
            rules = leader_rules if contract == "leader" else requirements(case,contract == "ordered")[-1]
            simplified,_ = simplify(rules)
            good = valid_masks(worlds,contract)
            for clauses in (rules,simplified):
                assert [m for m in range(len(worlds)) if protects(m,clauses)] == good
            exact = min(cost(m,prices) for m in good)
            upper = solve(prices,simplified)
            assert upper["exact"] in good and cost(upper["exact"],prices) == exact
            heuristic = min(cost(upper[k],prices) for k in ("forward","backwards"))
            raw = solve(prices,rules)
            assert raw["exact"] in good and cost(raw["exact"],prices) == exact
            raw_greedy = min(cost(raw[k],prices) for k in ("forward","backwards"))
            certified = fractional_certificate(heuristic,prices,simplified)
            assert not certified or heuristic == exact
            stats["masks_across_contracts"] += len(worlds)
            stats["checked_minima"] += 1
            stats["positive_fractional_proofs"] += bool(exact and certified)
            stats["reduced_greedy_above_optimum"] += heuristic > exact
            stats["raw_greedy_above_optimum"] += raw_greedy > exact
    return dict(seed=PROTECT_SEED,histories=1250,**stats)


def generated_appends():
    rng = Random(APPEND_SEED)
    stats = Counter()
    for _ in range(6000):
        n = rng.randrange(2,13)
        saved, omitted, full = [], [], []
        for i in range(n):
            width = rng.randrange(1,9)
            paths = rng.sample(range(12),rng.randrange(1,width+1))
            event = i,(width,paths)
            full.append(event)
            (saved if i == n-1 or rng.random() < 0.45 else omitted).append(event)
        expected = set(rank(full))
        live, residual = totals(saved), totals(omitted)
        for method in METHODS:
            answer,certain = read_header(live,write_summary(residual,method))
            if certain:
                assert set(answer) == expected
            if method == "Scalar":
                scalar = certain
            stats["header_no_fetch" if certain else "header_fetch"] += 1
        cap = max((value for value,_ in residual.values()),default=Fraction(0))
        bound = (n-2,0)
        tight = max((key for value,key in residual.values() if value == cap),default=bound)
        answer,clock = decision(live,cap,bound)
        answer2,stamped = decision(live,cap,tight)
        assert answer == answer2 and (not scalar or clock) and (not clock or stamped)
        assert not stamped or set(answer) == expected
        stats["clock_extra_certificates"] += clock and not scalar
        stats["stamped_extra_certificates"] += stamped and not clock
        header,pages = encode(residual)
        for plan in ("All","Threat","Sequential","StaticMax"):
            result,seen,amount = read_pages(live,Input(header,pages),plan)
            assert set(result) == expected and amount == sum(len(pages[i]) for i in seen)
            stats["page_queries"] += 1
    return dict(seed=APPEND_SEED,histories=6000,**stats)


def archived_protection():
    answers = read("protect/answers.json.gz")
    short = read("protect/shortlist/answers.json.gz")
    panels, tied, repeated, empty = {}, [], 0, 0
    for uid,panel,task,case in inputs():
        events,fixed,groups = case
        data = panels.setdefault(panel,dict(tasks=set(),windows=0,max_events=0,max_groups=0))
        data["tasks"].add(task)
        data["windows"] += 1
        data["max_events"] = max(data["max_events"],len(events))
        data["max_groups"] = max(data["max_groups"],len(groups))
        occupied = fixed
        contents = set()
        for group in groups:
            assert not occupied & group
            occupied |= group
            empty += group == 0
            ordered = tuple((w,tuple(paths)) for i,(w,paths) in enumerate(events) if group & (1 << i))
            repeated += ordered in contents
            contents.add(ordered)
        assert occupied == (1 << len(events))-1
        worlds = enumerate_worlds(case)
        fees = short[uid]["prices"]
        for contract in ("leader","set","ordered"):
            good = valid_masks(worlds,contract)
            for metric in (("unit","price") if contract == "leader" else ("price",)):
                prices = [1]*len(fees) if metric == "unit" else fees
                observed = (answers[uid][metric]["masks"]["exact"] if contract == "leader"
                            else short[uid][contract]["mask"])
                minimum,canonical = min((cost(m,prices),m) for m in good)
                assert observed in good and cost(observed,prices) == minimum
                if observed != canonical:
                    tied.append(dict(window=uid,contract=contract,metric=metric,observed=observed,
                                     smallest_integer=canonical,cost=minimum))
    overlap = len(panels["3"]["tasks"] & panels["4"]["tasks"])
    for p in panels.values():
        p["tasks"] = len(p["tasks"])
    return dict(panels=panels,shared_tasks_run3_run4=overlap,empty_optional=empty,
                repeated_optional_group_contents=repeated,optimum_integer_ties=tied)


def archived_appends():
    original = read("append/predictions.json.gz")
    graded = read("append/answers.json.gz")
    pages = read("append/blocks/predictions.json.gz")
    assert original.keys() == graded.keys() == pages.keys()
    checked = set()
    for uid,panel,task,saved,omitted,headers,observation in transitions():
        assert uid not in checked
        checked.add(uid)
        assert pages[uid]["run"] == panel and pages[uid]["task"] == task
        assert list(rank([*saved,*omitted,observation])) == graded[uid]["truth"]
        assert set(rank(saved)) == set(rank([*saved,*omitted]))
    assert checked == set(pages)
    panels, tasks = {}, {}
    for panel in ("3","4"):
        counts = Counter()
        tasks[panel] = set()
        for uid,row in pages.items():
            if row["run"] != panel:
                continue
            current,scalar = row["arms"]["Threat"],graded[uid]["arms"]["Scalar"]
            truth = graded[uid]["truth"]
            assert set(current["top"]) == set(truth)
            counts.update(transitions=1,
                          changed_order=int(current["top"] != truth),
                          threat_bytes=row["header"]+current["bytes"], threat_page_reads=len(current["pages"]),
                          static_bytes=row["header"]+row["arms"]["StaticMax"]["bytes"],
                          scalar_bytes=scalar["side"]+scalar["raw"], scalar_journal_reads=scalar["read"],
                          residual_journal_bytes=original[uid]["omitted_bytes"],
                          full_page_index_bytes=row["header"]+row["full"])
            tasks[panel].add(row["task"])
        panels[panel] = dict(tasks=len(tasks[panel]),**counts)
    return dict(panels=panels,shared_tasks_run3_run4=len(tasks["3"] & tasks["4"]))


def reproduce():
    return dict(generated_protection=generated_protection(),generated_appends=generated_appends(),
                archived_protection=archived_protection(),archived_appends=archived_appends())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    result = reproduce()
    artifact = HERE / "results.json"
    if args.verify:
        assert result == json.loads(artifact.read_bytes()), "audit results differ"
    else:
        with artifact.open("x",encoding="utf-8",newline="\n") as out:
            json.dump(result,out,sort_keys=True,indent=2)
            out.write("\n")
    print(json.dumps(result,sort_keys=True))
