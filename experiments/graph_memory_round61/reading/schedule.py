"""Cross-fit on other repositories and seal streaming actions before pooled scoring."""
import hashlib
import random
from collections import defaultdict
from data import HERE, digest, encode, load_rows, sources
from policy import COMPACT, FULL, fit_fold, stream

PRIMARY = 30
BUDGETS = (15, 30, 50, 75)
ORDERS = ("source", "reverse", *(str(i) for i in range(61032, 61052)))


def ordered(rows, order):
    seq = list(rows)
    if order == "reverse":
        seq.reverse()
    elif order != "source":
        # Derive a separate stable seed for each project.
        key = hashlib.sha256(f"{order}|{seq[0].repo}".encode()).digest()
        random.Random(key).shuffle(seq)
    return seq


def scenario(by_repo, outcomes, order, budget):
    streams = {p: ordered(s, order) for p, s in by_repo.items()}
    audits, schedules = {}, {}
    for test_repo, test in streams.items():
        others = [s for p, s in streams.items() if p != test_repo]
        train_ids = {r.ordinal for s in others for r in s}
        test_ids = {r.ordinal for r in test}
        assert train_ids.isdisjoint(test_ids) and len(train_ids | test_ids) == 99
        training_hits = {i: {a: v["hit"] for a, v in outcomes[i].items()} for i in train_ids}
        gains, fixed, fixed_scores = fit_fold(others, training_hits, budget)
        audits[test_repo] = dict(n_train=len(train_ids), fixed_format=fixed, train_scores=fixed_scores,
                                 gains={a: {v: str(g) for v, g in table.items()} for a, table in gains.items()})
        rules = {"adaptive": ("gain", None), "fixed_cv": ("gate", fixed), "compact_gate": ("gate", COMPACT),
                 "full_gate": ("gate", FULL), "compact_first": ("first", COMPACT), "full_first": ("first", FULL)}
        for rule, (mode, action) in rules.items():
            decisions = stream(test, budget, mode, action, gains)
            # A truncated future cannot change the actions for a prefix.
            for j in (1, len(test) // 2, len(test)):
                assert stream(test[:j], budget, mode, action, gains) == {r.ordinal: decisions[r.ordinal] for r in test[:j]}
            for r in test:
                schedules.setdefault(r.ordinal, {})[rule] = decisions[r.ordinal]
    return dict(order={p: [r.ordinal for r in s] for p, s in streams.items()}, folds=audits,
                plans=[schedules[i] for i in range(99)])


def build():
    rows, outcomes = load_rows()
    by_repo = defaultdict(list)
    for r in rows:
        by_repo[r.repo].append(r)
    return {f"{order}/{b}": scenario(by_repo, outcomes, order, b)
            for order in ORDERS for b in (BUDGETS if order == "source" else (PRIMARY,))}


def outputs():
    plan = encode("schedules.json.gz", build())
    pin = {**sources(), "schedules.json.gz": hashlib.sha256(plan).hexdigest(),
           **{n: digest(HERE/n) for n in ("PROTOCOL.md", "data.py", "policy.py", "schedule.py")}}
    return {"schedules.json.gz": plan, "schedule-seal.json": encode("schedule-seal.json", pin)}


if __name__ == "__main__":
    for name, blob in outputs().items():
        (HERE / name).write_bytes(blob)
