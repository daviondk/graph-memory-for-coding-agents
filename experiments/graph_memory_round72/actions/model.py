"""Learn an ordered three-slot policy from past operations in disjoint tasks."""
from collections import Counter
from itertools import product
from pathlib import Path
import hashlib
import sys
HERE = Path(__file__).resolve().parent
NATIVE = HERE.parent / "native"
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(NATIVE))
from io72 import read, save
from cohort import KNOWN, REPOS, RELEASES
from predict import inspect, scores

NAMES = ("touch", "reads", "edits", "last_search", "vote")


def select():
    ledger = read(NATIVE / "source-ledger.json.gz")
    exclude = set(KNOWN)
    for name in ("cohort.json", "alt-cohort.json"):
        exclude.update(r["id"] for r in read(NATIVE / name)["roster"])
    result = []
    for rel in RELEASES:
        for repo in REPOS:
            pool = [r for r in ledger if r.get("repo") == repo and r["release"] == rel
                    and r["id"] not in exclude and r["status"] == "eligible"]
            pool.sort(key=lambda r: hashlib.sha256(("R72-arg|"+r["key"]).encode()).digest())
            chosen = pool[:10]
            result.extend(chosen)
            exclude.update(r["id"] for r in chosen)
    assert len({r["id"] for r in result}) == len(result)
    return result


def unique(items):
    return list(dict.fromkeys(items))


def queues(prefix):
    old = [(u[1],u[2]) for u in prefix if u[1]]
    seen_search = set()
    searches = []
    for row, _, _ in prefix:
        key = tuple(row)
        if key and key not in seen_search:
            seen_search.add(key)
            searches.append(row)
    q = [unique(p for _,p in reversed(old)),
         unique(p for kind,p in reversed(old) if kind == "read"),
         unique(p for kind,p in reversed(old) if kind == "edit"),
         searches[-1] if searches else [], scores(dict(enumerate(searches)))]
    return q, unique(q[0] + q[3] + q[4])


def apply(state, program):
    q, backup = state
    output = []
    for op in program:
        for pool in (q[op], backup):
            p = next((p for p in pool if p not in output), None)
            if p is not None:
                output.append(p)
                break
    return output


def contexts(record, labels):
    nodes, chains, _, _, _ = inspect(record["nodes"])
    for i, chain in chains.items():
        if len(chain) < 2:
            continue
        previous = chain[:-1]
        prefix = [(nodes[j]["fs"], *labels.get(str(j), [None, None])) for j in previous]
        yield i, nodes[i]["parent"], previous, queues(prefix)


def learn():
    source = read(NATIVE / "projection.json.gz")
    truth = read(NATIVE / "closed-labels.json.gz")
    train = []
    for src in source:
        labels = truth[src["id"]]
        for i, _, _, state in contexts(src, labels):
            if str(i) in labels:
                kind, path = labels[str(i)]
                train.append((kind, path, state))
    fits = {}
    for typ in ("all", "read", "edit"):
        group = [(p, state) for kind,p,state in train if typ == "all" or typ == kind]
        best = None
        for program in product(range(5), repeat=3):
            results = Counter()
            for p, state in group:
                rank = apply(state, program)
                if p in rank:
                    results[rank.index(p)+1] += 1
            switches = sum(a != b for a,b in zip(program,program[1:]))
            objective = (sum(results.values()), results[1], results[1]+results[2], -switches)
            if best is None or objective > best[0]:
                best = (objective, program)
        fits[typ] = dict(program=best[1], instructions=[NAMES[j] for j in best[1]], n=len(group), fit=best[0])
    return fits


def forecast_one(src, labels, fits):
    rows = []
    for i, parent, prev, state in contexts(src, labels):
        modes = {t: v["program"] for t,v in fits.items()}
        modes.update({name: [j]*3 for j,name in enumerate(NAMES)})
        modes["mixed"] = [0,3,0]
        rows.append(dict(node=i, parent=parent, prefix=prev,
                         candidates=state[1], predictions={t: apply(state, prog) for t,prog in modes.items()}))
    return rows


if __name__ == "__main__":
    verify = "--verify" in sys.argv
    sample, fits = select(), learn()
    save(HERE / "roster.json.gz", sample, verify)
    save(HERE / "training.json", fits, verify)
    print("New tasks", len(sample), "bytes", sum(r["bytes"] for r in sample), "development", fits)
