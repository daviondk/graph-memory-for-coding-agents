"""Prepare the sealed inference pack using only public contracts, buggy code and example tests."""
import argparse
import ast
import collections
import gzip
import json
import re
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

import safe69

HERE = Path(__file__).resolve().parent
REV = "e17a8f6470264286bc6a52eb8263582083bf3bf6"
URL = f"https://raw.githubusercontent.com/bigcode-project/octopack/{REV}/evaluation/create/humaneval-x/data/python/data/humanevalpack.jsonl"
FIELDS = ("task_id", "entry_point", "declaration", "prompt", "docstring", "buggy_solution", "example_test")
MODES = ("empty", "recent", "first_failure", "contrastive", "full")


def digest(value):
    return sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()


def write(name, value):
    data = (json.dumps(value, ensure_ascii=False, indent=None if name.endswith(".gz") else 2, sort_keys=True) + "\n").encode()
    (HERE / name).write_bytes(gzip.compress(data, mtime=0) if name.endswith(".gz") else data)


def read(name):
    raw = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)


def selected(records):
    bad = [i for i, v in enumerate(records) if not v["match"]]
    passing = set().union(*(set(v["lines"]) for v in records if v["match"]))
    def key(i):
        visited = set(records[i]["lines"])
        return len(visited - passing), len(visited), -i
    return dict(empty=[], recent=[len(records) - 1], first_failure=[bad[0]],
                contrastive=[max(bad, key=key)], full=list(range(len(records))))


def prepare():
    raw = urlopen(URL, timeout=30).read()
    rows = [{k: row[k] for k in FIELDS} for row in map(json.loads, raw.splitlines())]
    counts, eligible, allocation = collections.Counter(), [], {}
    for row in rows:
        counts["public_rows"] += 1
        source = (row["declaration"].rstrip() + "\n" + row["buggy_solution"].rstrip() + "\n").lstrip("\n")
        if len(row["buggy_solution"]) > 1800 or len([x for x in row["buggy_solution"].splitlines() if x.strip()]) > 64:
            counts["over_source_size"] += 1
            continue
        if not safe69.validate(source):
            counts["outside_pure_subset"] += 1
            continue
        raw_cases, _ = safe69.literals(row["example_test"])
        keys, examples = set(), []
        for ex in raw_cases:
            key = ex["args"]
            if key not in keys:
                keys.add(key)
                examples.append(ex)
        if len(examples) < 2:
            counts["fewer_than_two_literal_examples"] += 1
            continue
        out = safe69.sandbox(dict(source=source, entry=row["entry_point"], cases=examples[:6]))
        if out["status"] != "ok" or any(e["kind"] == "budget" for e in out.get("observations", [])):
            counts["public_execution_unavailable"] += 1
            continue
        records = out["observations"]
        if not {True, False} == {e["match"] for e in records}:
            counts["all_pass" if records[0]["match"] else "all_fail"] += 1
            continue
        doc = ast.get_docstring(ast.parse(row["prompt"]).body[-1]) or ""
        doc = re.split(r"(?im)^[ \t]*(?:>>>|(?:for )?examples?\s*[:.]?)", doc, maxsplit=1)[0].strip()
        sample = dict(id=row["task_id"], entry=row["entry_point"], description=doc, source=source,
                      observations=records, selected=selected(records))
        recent = records[-1]["match"]
        counts["mixed_recent_pass" if recent else "mixed_recent_fail"] += 1
        eligible.append(sample)
        allocation[sample["id"]] = dict(recent_pass=recent, examples=len(records),
                                        selected={k:v for k,v in sample["selected"].items() if k != "full"})
    order = lambda ex: digest("R69/HumanEvalFix/" + ex["id"])
    p = sorted([e for e in eligible if e["observations"][-1]["match"]], key=order)
    f = sorted([e for e in eligible if not e["observations"][-1]["match"]], key=order)
    chosen = (p[:12] + f + p[12:])[:16]
    assert len({e["id"] for e in chosen}) == len(chosen)
    return chosen, dict(source_url=URL, raw_sha256=digest(raw), counts=dict(counts), eligible=allocation,
                        selected=[e["id"] for e in chosen], contrasts={
        f"{a}/{b}": sum(e["selected"][a] != e["selected"][b] for e in chosen)
        for i,a in enumerate(MODES) for b in MODES[i+1:]})


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    panel, ledger = prepare()
    if args.verify:
        assert panel == read("panel.json.gz") and ledger == read("roster.json")
    else:
        write("panel.json.gz", panel)
        write("roster.json", ledger)
    print(json.dumps({k: ledger[k] for k in ("counts","selected","contrasts")}))
