"""Prequential path prediction using only previously observed editor paths in the same trace."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path, PurePosixPath
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
R57 = HERE.parents[1] / "graph_memory_round57/agent_trace"
sys.path.insert(0, str(R57))
from extract import read, save

FIXED = ("mru", "frequency", "markov", "stack", "smooth")
METHODS = (*FIXED, "repo_gate")
PROTOCOL_SHA = "7ea0fe2f050fe3ff992ef95449a58ed34d25197f63e700200c21ff97b3f64a6b"


def parent(path):
    return str(PurePosixPath(path).parent)


class State:
    def __init__(self):
        self.stack = []
        self.visits = Counter()
        self.latest = {}
        self.edges = defaultdict(Counter)
        self.directories = defaultdict(Counter)
        self.current = None

    def observe(self, path, step):
        if self.current == path:
            return
        if self.current is not None:
            self.edges[self.current][path] += 1
            self.directories[parent(self.current)][parent(path)] += 1
        self.current = path
        self.latest[path] = step
        self.visits[path] += 1
        if path in self.stack:
            del self.stack[self.stack.index(path)+1:]
        else:
            self.stack.append(path)

    def smooth(self, mru):
        if not mru:
            return []
        base = {p: 0.5**i for i, p in enumerate(mru, start=1)}
        total = sum(base.values())
        prior = {p: val / total for p, val in base.items()}
        group_mass = Counter()
        for p in mru:
            group_mass[parent(p)] += prior[p]
        counts = self.directories[parent(self.current)]
        denom = 2 + sum(counts[g] for g in group_mass)
        catalog_prior = {p: (2 * prior[p] + counts[parent(p)] * prior[p] / group_mass[parent(p)]) / denom for p in mru}
        transitions = self.edges[self.current]
        return sorted(mru, key=lambda p: -(transitions[p] + 2 * catalog_prior[p]))

    def predict(self):
        mru = sorted((p for p in self.latest if p != self.current), key=self.latest.get, reverse=True)
        interrupted = list(reversed(self.stack[:-1]))
        remaining = set(mru) - set(interrupted)
        result = dict(mru=mru, frequency=sorted(mru, key=lambda p: -self.visits[p]),
                      markov=sorted(mru, key=lambda p: -self.edges[self.current][p]),
                      stack=interrupted + [p for p in mru if p in remaining], smooth=self.smooth(mru))
        assert all(len(v) == len(mru) and set(v) == set(mru) for v in result.values())
        return result


def forecasts(trace):
    state = State()
    records = []
    last = []
    for step, event in enumerate(trace["events"]):
        if len(event) != 3 or not event[2]:
            continue
        # The complete ranking exists before the newly observed path is processed.
        ranks = state.predict() if state.current is not None else {}
        target = event[1]
        if state.current is not None and target != state.current:
            records.append(dict(step=step, action=event[0], context=last[-5:], target=target, ranks=ranks))
        if state.current != target:
            last.append(target)
        state.observe(target, step)
    return dict(repo=trace["repo"], issue=trace["issue"], actor=trace["actor"], predictions=records)


def first(rank):
    return rank[0] if rank else None


def train_gate(sessions):
    gates = {}
    for repo in sorted({s["repo"] for s in sessions}):
        train = [r for s in sessions if s["repo"] != repo for r in s["predictions"]
                 if first(r["ranks"]["mru"]) != first(r["ranks"]["stack"])]
        success = {m: sum(first(r["ranks"][m]) == r["target"] for r in train) for m in ("mru", "stack")}
        gates[repo] = dict(train_disagreements=len(train), success=success,
                           chosen="stack" if success["stack"] > success["mru"] else "mru")
    for session in sessions:
        for record in session["predictions"]:
            record["ranks"]["repo_gate"] = record["ranks"][gates[session["repo"]]["chosen"]]
    return gates


def measure(rows):
    methods = {}
    for name in METHODS:
        positions = [r["ranks"][name].index(r["target"]) + 1 if r["target"] in r["ranks"][name] else 0 for r in rows]
        methods[name] = dict(hit1=sum(n == 1 for n in positions), hit3=sum(0 < n <= 3 for n in positions),
                             mrr=sum(1 / n for n in positions if n) / len(rows) if rows else None)
    changes = [r for r in rows if first(r["ranks"]["mru"]) != first(r["ranks"]["stack"])]
    return dict(n=len(rows), reachable=sum(r["target"] in r["ranks"]["mru"] for r in rows),
                methods=methods, disagreement=len(changes),
                stack_wins=sum(first(r["ranks"]["stack"]) == r["target"] for r in changes),
                mru_wins=sum(first(r["ranks"]["mru"]) == r["target"] for r in changes))


def groups(sessions):
    rows = [r for s in sessions for r in s["predictions"]]
    known = [r for r in rows if r["target"] in r["ranks"]["mru"]]
    return dict(all=measure(rows), reachable=measure(known), two_or_more=measure([r for r in known if len(r["ranks"]["mru"]) >= 2]))


def paired(sessions):
    issues = sorted({s["issue"] for s in sessions})
    matrix = []
    for i in issues:
        stats = groups([s for s in sessions if s["issue"] == i])["all"]
        matrix.append([stats["methods"]["stack"]["hit1"] - stats["methods"]["mru"]["hit1"], stats["n"]])
    rng = np.random.default_rng(61119)
    weights = rng.multinomial(len(issues), np.full(len(issues), 1 / len(issues)), size=20000)
    delta, n = (weights @ np.array(matrix)).T
    return dict(issues=len(issues), with_switch=sum(n > 0 for d, n in matrix),
                ratio=sum(d for d, n in matrix)/sum(n for d, n in matrix),
                ci95=np.quantile(delta[n > 0]/n[n > 0], [.025, .975]).tolist())


def check_archive(sessions):
    reference = {}
    for s in read(R57/"forecasts.json.gz"):
        for r in s["predictions"]:
            if r["target"] != r["current"]:
                reference[s["issue"],s["actor"],r["at"]] = [p for p in r["ranks"]["lru"] if p != r["current"]]
    own = {(s["issue"], s["actor"], r["step"]): r for s in sessions for r in s["predictions"] if r["action"] == "open"}
    assert own.keys() == reference.keys()
    for key in own:
        assert own[key]["ranks"]["mru"] == reference[key]
    matched = [r for r in own.values() if r["target"] in r["ranks"]["mru"]]
    return dict(verified_open_switches=len(own), reachable=len(matched),
                mru_hit1=sum(first(r["ranks"]["mru"]) == r["target"] for r in matched))


def examples(sessions):
    results = {}
    for s in sorted(sessions, key=lambda t: (t["issue"], t["actor"])):
        for r in s["predictions"]:
            mru, stack = (first(r["ranks"][p]) for p in ("mru","stack"))
            if mru != stack:
                label = "mru" if mru == r["target"] else "stack" if stack == r["target"] else "both_missed"
                results.setdefault(label, dict(issue=s["issue"], actor=s["actor"], step=r["step"], context=r["context"],
                                               mru=mru, stack=stack, target=r["target"]))
    return results


def run():
    assert sha256((HERE/"PROTOCOL_RU.md").read_bytes()).hexdigest() == PROTOCOL_SHA
    inputs = read(R57/"prefixes.json.gz")
    sessions = [forecasts(t) for t in inputs]
    gates = train_gate(sessions)
    result = dict(overall=groups(sessions), gates=gates, paired=paired(sessions), r57=check_archive(sessions),
                  examples=examples(sessions), input_sha256=sha256((R57/"prefixes.json.gz").read_bytes()).hexdigest(),
                  bootstrap_seed=61119, traces=len(sessions),
                  by_repo={k: groups([s for s in sessions if s["repo"] == k]) for k in gates},
                  by_actor={a: groups([s for s in sessions if s["actor"] == a]) for a in sorted({s["actor"] for s in sessions})})
    return {"predictions.json.gz": sessions, "results.json": result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    outputs = run()
    for name, obj in outputs.items():
        if args.verify:
            assert read(HERE / name) == obj
        else:
            save(HERE / name, obj)
    print(outputs["results.json"]["overall"], outputs["results.json"]["paired"], outputs["results.json"]["r57"])
