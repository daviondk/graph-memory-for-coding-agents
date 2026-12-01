"""Independently grade sealed schedules on the pinned official-ID projection."""
from collections import Counter, defaultdict
from itertools import product
import random
from data import HERE, digest, encode, load_rows, read
from policy import COMPACT, FULL, SKIP
from schedule import PRIMARY


def summarize(rows, outcomes, actions):
    counts = Counter(actions)
    values = [outcomes[r.ordinal][a] for r, a in zip(rows, actions, strict=True)]
    return dict(n=len(rows), hits=sum(v["hit"] for v in values), output=sum(v["output"] for v in values),
                first=sum(v["first"] for v in values), last=sum(v["last"] for v in values),
                guaranteed=sum(v["guaranteed"] for v in values), calls=counts[COMPACT]+counts[FULL],
                compact=counts[COMPACT], full=counts[FULL],
                tokens=sum(0 if a == "lexical" else r.cost(a) for r, a in zip(rows, actions)))


def contrast(rows, outcomes, a, b):
    groups = defaultdict(list)
    for r, x, y in zip(rows, a, b, strict=True):
        groups[r.repo].append(outcomes[r.ordinal][x]["hit"] - outcomes[r.ordinal][y]["hit"])
    groups = {p: {"delta":sum(v), "n":len(v), "wins":v.count(1), "losses":v.count(-1)} for p,v in groups.items()}
    blocks = [(v["delta"], v["n"]) for v in groups.values()]
    delta = sum(d for d, n in blocks)
    nonzero = [d for d, n in blocks if d]
    extremes = sum(abs(sum(s*d for s,d in zip(signs, nonzero))) >= abs(delta)
                   for signs in product((-1,1), repeat=len(nonzero)))
    rng = random.Random(61031)
    boot = []
    for _ in range(20000):
        sample = rng.choices(blocks, k=len(blocks))
        boot.append(100*sum(d for d,n in sample)/sum(n for d,n in sample))
    boot.sort()
    wins, losses = [sum(v[key] for v in groups.values()) for key in ("wins", "losses")]
    return dict(wins=wins,losses=losses,ties=len(rows)-wins-losses,delta_hits=delta,
                micro_pp=100*delta/len(rows), macro_pp=100*sum(d/n for d,n in blocks)/len(blocks),
                conditional_cluster_boot95_pp=[boot[499],boot[19499]],
                descriptive_cluster_signflip_two_sided=extremes/(2**len(nonzero)),by_repo=groups)


def outputs():
    pin = read(HERE / "schedule-seal.json")
    assert pin["schedules.json.gz"] == digest(HERE / "schedules.json.gz")
    rows, outcomes = load_rows()
    schedules = read(HERE / "schedules.json.gz")
    all_totals, primary = {}, {}
    observations = []
    for r in rows:
        observations.append({"ordinal":r.ordinal,"repo":r.repo,"votes":r.votes,
                             "costs":{a:r.cost(a) for a in (SKIP,COMPACT,FULL)},"outcomes":outcomes[r.ordinal]})
    for key, scenario in schedules.items():
        order, pct = key.split("/")
        budget = int(pct)
        plans = scenario["plans"]
        by_rule = {rule:[plan[rule] for plan in plans] for rule in plans[0]}
        totals = {rule:summarize(rows, outcomes, actions) for rule, actions in by_rule.items()}
        for p, ordinals in scenario["order"].items():
            for actions in by_rule.values():
                spent = cap = 0
                for i in ordinals:
                    assert rows[i].repo == p
                    cap += rows[i].full_tokens * budget
                    spent += 100 * rows[i].cost(actions[i])
                    assert spent <= cap
        all_totals[key] = totals
        if key == f"source/{PRIMARY}":
            primary = {"paired":contrast(rows,outcomes,by_rule["adaptive"],by_rule["fixed_cv"]),
                       "by_repo":{p:{rule:summarize([rows[i] for i in ids],outcomes,[a[i] for i in ids])
                                     for rule,a in by_rule.items()} for p,ids in scenario["order"].items()}}
    unlimited = {a:summarize(rows,outcomes,[a]*len(rows)) for a in (SKIP,"lexical",COMPACT,FULL)}
    unlimited["r60_gate"] = summarize(rows, outcomes, [FULL if r.votes < 3 else SKIP for r in rows])
    cap = {n:sum(n*sum(r.full_tokens for r in rows if r.repo == p)//100 for p in {r.repo for r in rows})
           for n in (15, 30, 50, 75)}
    result = dict(estimand="Any linked session among original 300, archived Qwen3.8 27B choices",
                  per_repository_cap_summed=cap, unbudgeted=unlimited, primary=primary, scenarios=all_totals)
    return {"results.json":encode("results.json",result), "item-outcomes.json.gz":encode("item-outcomes.json.gz",observations)}


if __name__ == "__main__":
    for name, blob in outputs().items():
        (HERE / name).write_bytes(blob)
