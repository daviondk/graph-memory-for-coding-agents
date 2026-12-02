"""Fit one ordinal support threshold on the authorized training rows and seal every slate."""
import argparse
from collections import Counter
from fractions import Fraction
import json

from common import HERE, HASHES, cohorts, digest, load, persist, prior_bytes

VIEWS = ("BM25", "Contriever", "Stella", "Exhaustive")
RULES = {"Keep": None, "Gate4": (4, 2), "Gate32": (3, 2),
         "Gate3": (3, 1), "Gate2": (2, 1)}
FILES = ("PROTOCOL_RU.md", "common.py", "project_dev.py", "predict.py",
         "train.json.gz", "fit.json", "predictions.json.gz")


def proposal(row, k):
    base = row["base"]
    papr = base["Papr"][:k]
    orders = [base[v] for v in VIEWS]
    assert len(set(papr)) == k and all(len(o) == len(set(o)) == 5 for o in orders)
    voters, points = Counter(), Counter()
    seen = list(dict.fromkeys(x for order in orders for x in order))
    for order in orders:
        voters.update(order[:k])
        points.update({value: 5 - i for i, value in enumerate(order)})
    outside = [x for x in seen if x not in papr]
    weak_slot = min(range(1, k), key=lambda i: (voters[papr[i]], points[papr[i]], -i))
    weak = papr[weak_slot]
    incoming = None
    counts = [0, 0]
    stella_gap = 0
    changed = list(papr)
    if outside:
        papr_order = base["Papr"]
        def rank(order, item):
            return order.index(item) + 1 if item in order else 6
        incoming = max(outside, key=lambda x: (voters[x], points[x], -rank(papr_order, x)))
        counts = [voters[incoming], voters[incoming] - voters[weak]]
        stella_gap = rank(base["Stella"], weak) - rank(base["Stella"], incoming)
        changed[weak_slot] = incoming
    return dict(papr=papr, forced=changed, outside=outside, votes=counts, single=stella_gap,
                union=len(seen), slot=weak_slot, incoming=incoming)


def enabled(plan, rule):
    return (plan["incoming"] is not None and RULES[rule] is not None and
            all(a >= b for a, b in zip(plan["votes"], RULES[rule])))


def calibrate(plans, training):
    counts, ranked = {}, []
    for priority, rule in enumerate(RULES):
        sizes, net = Counter(), Counter()
        changes = 0
        for key, (component, gold) in training.items():
            case = plans[int(key)]
            sizes[component] += 1
            if enabled(case, rule):
                net[component] += int(set(gold) <= set(case["forced"])) - int(set(gold) <= set(case["papr"]))
                changes += 1
        gain = sum(Fraction(net[c], n) for c, n in sizes.items()) / len(sizes)
        counts[rule] = dict(component_mean=str(gain), question_net=sum(net.values()), swaps=changes,
                            components=len(sizes))
        ranked.append((gain, -changes, -priority, rule))
    return dict(selected=max(ranked)[-1], rows=len(training), candidates=counts)


def shifts(plans, ties, groups, rule):
    selected = {i for i, item in enumerate(plans) if enabled(item, rule)}
    by_hash, by_stella = set(), set()
    for ids in groups.values():
        count = len(set(ids) & selected)
        eligible = [i for i in ids if plans[i]["incoming"] is not None]
        by_hash.update(sorted(eligible, key=lambda i: ties[i])[:count])
        by_stella.update(sorted(eligible, key=lambda i: (-plans[i]["single"], ties[i]))[:count])
        assert len(set(ids) & by_hash) == len(set(ids) & by_stella) == count
    return selected, by_hash, by_stella


def predictions():
    rows = json.loads(prior_bytes("blind.json.gz"))
    assert [r["row"] for r in rows] == list(range(500))
    groups = cohorts()
    training = load("train.json.gz")
    assert set(map(int, training)) == set(groups["dev"])
    plans = {k: [proposal(row, k) for row in rows] for k in (3, 5)}
    fit = calibrate(plans[3], training)
    ties = [digest(("840201|" + row["query_sha256"]).encode()) for row in rows]
    assert len(set(ties)) == len(ties)
    forecasts = {}
    for k in (3, 5):
        panel = plans[k]
        selectors = {}
        for name, rule in (("Hybrid", fit["selected"]), ("Gate3", "Gate3")):
            selected, h, s = shifts(panel, ties, groups, rule)
            selectors.update({name: selected, name + "Hash": h, name + "Single": s})
        outputs = []
        for i, (row, p) in enumerate(zip(rows, panel)):
            arms = {name: p["forced"] if i in ids else p["papr"] for name, ids in selectors.items()}
            arms.update(Papr=p["papr"], PaprRaw=row["base"]["PaprRaw"][:k],
                        Open=row["open"][:k], Forced=p["forced"])
            for name, slate in arms.items():
                assert len(slate) == k and (name == "PaprRaw" or len(set(slate)) == k)
                if name in selectors or name == "Forced":
                    assert slate[0] == p["papr"][0] and sum(a != b for a, b in zip(slate, p["papr"])) <= 1
            outputs.append(dict(arms=arms, outside=p["outside"], votes=p["votes"], union=p["union"],
                                weak_slot=p["slot"], incoming=p["incoming"]))
        forecasts[str(k)] = outputs
    return fit, forecasts


def seal():
    return dict(protocol_commit="5c0bc11b", prior=HASHES,
                files={name: digest((HERE / name).read_bytes()) for name in FILES})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    fit, outputs = predictions()
    persist("fit.json", fit, args.verify)
    persist("predictions.json.gz", outputs, args.verify)
    persist("seal.json", seal(), args.verify)
    print("Selected", fit["selected"], "on 125 development rows. Sealed 500 slates per method at both k.")
