"""Replay a historical file memory on published, unordered agent answers."""
import argparse
import ast
from collections import Counter
import re
import sys
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import forecast as previous

UP = "https://raw.githubusercontent.com/CodeAssureLabs/subsystem-agents-localization/d1704ac22bd5ba4e39e29dbf27744bf5bfc6008e/"
RUN_SHA = "ca98f17b272f28c68f5b49b537a24fb951690f9e7e087136befc6642e1906916"
SCORER_SHA = "228d631a2715e670b0ff3eb1cbb6cb4940e9cacf1a440ddf418edc71aee375d3"
WINDOWS = ("openlibrary", "qutebrowser")
TYPES = ("SRC", "PR_EXIST")
WRITERS = previous.WRITERS
KEYS = previous.KEYS


def get(path, digest):
    response = requests.get(UP + path, timeout=30)
    response.raise_for_status()
    assert previous.sha256(response.content).hexdigest() == digest
    return response


def author_functions():
    text = get("scripts/common.py", SCORER_SHA).text
    selected = []
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in {"TEST_DIRS", "NON_SOURCE_PREFIXES", "NON_SOURCE_FILES"}:
                selected.append(node)
        if isinstance(node, ast.FunctionDef) and node.name in {"is_source", "prf", "score_instance", "micro"}:
            selected.append(node)
    assert len(selected) == 7
    env = {"re": re}
    exec(compile(ast.Module(body=selected, type_ignores=[]), "<pinned scoring functions>", "exec"), env)
    return env


def inputs():
    ref = get("data/runs.json", RUN_SHA).json()["runs"]
    calendar, _ = previous.histories()
    exclude = {"agentless", "rrl", "cosil", "locagent"}
    methods = set.intersection(*(set(ref[w]) for w in WINDOWS))
    rows = []
    paths = {p for task in previous.load(previous.OLD/"labels.jsonl.gz") for p in task["gold"]}
    for m in sorted(methods - exclude):
        if m.endswith("_r0"):
            continue
        repeats = min(len(ref[w][m]) for w in WINDOWS)
        for rep in range(repeats):
            for task, info in sorted(calendar.items()):
                w = info["repo"].split("/")[-1]
                row = ref[w][m][rep]["instances"][task]
                predicted = row["pred"]
                assert predicted == sorted(set(predicted))
                paths.update(predicted)
                rows.append(dict(method=m, run=rep+1, id=task, files=predicted,
                                 run_commit=row.get("commit")))
    source = author_functions()["is_source"]
    previous.save(ROOT/"inputs.json.gz", rows, False)
    previous.save(ROOT/"scope.json.gz", {p: source(p) for p in sorted(paths)}, False)


def store_observation(predicted, changes):
    order = previous.stable
    n = min(4, len(predicted), len(changes))
    return {"proposal": sorted(predicted, key=order)[:n],
            "outcome": (sorted(predicted & changes, key=order)
                        + sorted(changes - predicted, key=order))[:n]}


def swap(answer, history, lookup):
    counts = {k: Counter() for k in KEYS}
    for episode in history:
        hits = answer.intersection(episode)
        for p in episode:
            counts["frequency"][p] += 1
            if hits - {p}:
                counts["edge"][p] += 1
    choices = {}
    for key, cnt in counts.items():
        out = None
        probes = []
        if answer:
            loser = min(answer, key=lambda p: (cnt[p], previous.stable(p)))
            outside = sorted((p for p in cnt if p not in answer and cnt[p] > cnt[loser]),
                             key=lambda p: (-cnt[p], previous.stable(p)))
            for candidate in outside[:8]:
                status = lookup(candidate)
                probes.append([candidate, status])
                if status == 200:
                    out = [loser, candidate]
                    break
        choices[key] = {"swap": out, "probes": probes}
    return choices


def replay(verify):
    source = previous.load(ROOT/"scope.json.gz")
    rows = previous.load(ROOT/"inputs.json.gz")
    calendar, donors = previous.histories()
    gold = {r["id"]: set(r["gold"]) for r in previous.load(previous.OLD/"labels.jsonl.gz")}
    cases = {}
    for row in rows:
        cases.setdefault((row["method"], row["run"]), {})[row["id"]] = set(row["files"])
    exists = previous.Existence(False)
    exists.path = ROOT/"head.json.gz"
    exists.verify = verify
    exists.records = previous.load(exists.path if verify else previous.HERE/"existence.json")
    predictions = []
    sealed_writes = []
    for (method, rep), raw in sorted(cases.items()):
        assert set(raw) == set(calendar)
        for kind in TYPES:
            def scope(paths):
                return {p for p in paths if kind == "PR_EXIST" or source[p]}
            current = {i: scope(s) for i, s in raw.items()}
            for i, answer in sorted(current.items()):
                # Construct exclusively from the recipient's ancestor receipts.
                past = [(d, store_observation(current[d], scope(gold[d]))) for d in sorted(donors[i])]
                assert i not in donors[i]
                assert all(len(obs["proposal"]) == len(obs["outcome"]) for _, obs in past)
                info = calendar[i]
                def lookup(path):
                    return exists.check(info["repo"], info["base"], path)
                policy = {w: swap(answer, [obs[w] for _, obs in past], lookup) for w in WRITERS}
                predictions.append(dict(method=method, run=rep, kind=kind, id=i,
                                        original=sorted(answer), policies=policy))
            for i, answer in sorted(current.items()):
                sealed_writes.append(dict(method=method, run=rep, kind=kind, id=i,
                                          **store_observation(answer, scope(gold[i]))))
    if not verify:
        exists.records = {k: exists.records[k] for k in exists.used}
    exists.finish()
    for path, obj in (("predictions.json.gz", predictions), ("writes.json.gz", sealed_writes)):
        previous.save(ROOT/path, obj, verify)
    files = [ROOT / p for p in ("sets.py", "PROTOCOL_RU.md", "PROTOCOL_AMEND_RU.md", "scope.json.gz",
                                "inputs.json.gz", "head.json.gz", "predictions.json.gz", "writes.json.gz")]
    files += [previous.HERE/"forecast.py", previous.SOURCES[2], *previous.SOURCES[3:]]
    seal = {p.relative_to(previous.EXP).as_posix(): previous.sha256(p.read_bytes()).hexdigest() for p in files}
    previous.save(ROOT/"seal.json", seal, verify)
    print("Predictions", len(predictions), "configs", len(cases), "HEAD responses", Counter(exists.records.values()))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    if not args.verify:
        inputs()
    replay(args.verify)
