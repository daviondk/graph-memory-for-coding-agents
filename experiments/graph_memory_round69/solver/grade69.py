"""Score immutable edits on the pinned authors' complete test and distinct held-out literal cases."""
import argparse
import ast
from collections import Counter
import json
from itertools import product
from math import comb
from urllib.request import urlopen
from design69 import HERE, MODES, URL, digest, read, write
from safe69 import literals, sandbox, validate


def patch(case, response):
    old = case["source"].splitlines()
    a, sep, replacement = response.strip().partition("|")
    if not sep or not a.isdigit() or not (1 <= int(a) <= len(old)) or not replacement.strip() or "\n" in replacement:
        return None, "invalid_format"
    i = int(a) - 1
    tree = ast.parse(case["source"])
    start = next(f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == case["entry"])
    if not start.lineno < i + 1 <= start.end_lineno or not old[i].strip() or old[i].lstrip().startswith("#"):
        return None, "outside_body"
    if ";" in replacement or "\\" == replacement.strip()[-1] or "__" in replacement:
        return None, "outside_one_statement"
    new = old.copy()
    new[i] = old[i][:len(old[i]) - len(old[i].lstrip())] + replacement.strip()
    candidate = "\n".join(new) + "\n"
    if not validate(candidate):
        return None, "invalid_or_outside_pure_subset"
    return candidate, "unchanged" if old == new else "applied"


def outcome(case, test, source, public, held):
    entry = case["entry"]
    if source is None:
        return dict(full=False, full_status="invalid_edit", public=False, public_matches=0,
                    novel_matches=0, public_total=len(public), novel_total=len(held), novel_status="invalid_edit")
    cases = sandbox(dict(source=source, entry=entry, cases=public + held))
    official = sandbox(dict(source=source, entry=entry, suite=test))
    obs = cases.get("observations", [])
    np = len(public)
    return dict(full=official.get("passed", False), full_status=official.get("exception") or official.get("outcome", official["status"]),
                suite_unsupported=official["status"] == "unapproved_suite",
                public=len(obs) >= np and all(item["match"] for item in obs[:np]),
                public_matches=sum(item["match"] for item in obs[:np]), novel_matches=sum(item["match"] for item in obs[np:]),
                public_total=np, novel_total=len(held), novel_status=cases["status"])


def pair(cases, left, right):
    selected = [c for c in cases if not c["unscorable"]]
    wins = sum(c["by_mode"][left]["full"] and not c["by_mode"][right]["full"] for c in selected)
    losses = sum(c["by_mode"][right]["full"] and not c["by_mode"][left]["full"] for c in selected)
    n = len(selected)
    disagree = wins + losses
    p = min(1.0, sum(comb(disagree, i) for i in range(min(wins, losses) + 1)) * 2 / 2**disagree)
    unknown = len(cases) - n
    return dict(scored=n, wins=wins, losses=losses, ties=n-wins-losses, sign_p=p,
                delta_itt_bounds=[wins-losses-unknown,wins-losses+unknown])


def evaluate():
    signatures = read("decision-seal.json")
    assert all(digest((HERE / file).read_bytes()) == sig for file, sig in signatures.items())
    panel, decisions, roster = read("panel.json.gz"), read("decisions.json"), read("roster.json")
    raw = urlopen(URL, timeout=30).read()
    assert digest(raw) == roster["raw_sha256"]
    ids = set(roster["selected"])
    tests = {row["task_id"]: row["test"] for row in map(json.loads, raw.splitlines()) if row["task_id"] in ids}
    assert ids == set(tests) == set(decisions)
    rows = []
    for case in panel:
        q = case["id"]
        public = [{k:v[k] for k in ("args", "expect", "truth")} for v in case["observations"]]
        public_args = {v["args"] for v in public}
        direct, n_assert = literals(tests[q])
        novel = [e for e in direct if e["args"] not in public_args]
        original = case["source"]
        policies, source = {}, {}
        data = decisions[q]
        for mode, slot in data["assignment"].items():
            resp = data["calls"][slot["call"]]["text"]
            source[mode], policies[mode] = patch(case, resp)
        source["original"], policies["original"] = original, "baseline"
        cache = {s: outcome(case, tests[q], s, public, novel) for s in dict.fromkeys(source.values())}
        results = {m: dict(cache[s], status=policies[m], source_sha=digest(s) if s else None) for m,s in source.items()}
        unavailable = results["original"].get("suite_unsupported", False)
        assert not any(v.get("suite_unsupported", False) != unavailable
                       for v in results.values() if v["full_status"] != "invalid_edit")
        rows.append(dict(id=q, entry=case["entry"], suite_sha=digest(tests[q]), assert_nodes=n_assert,
                         literal_nodes=len(direct), novel_nodes=len(novel), unscorable=unavailable,
                         public_total=len(public), selected=case["selected"], by_mode=results))
    modes = ["original", *MODES]
    totals = {}
    for mode in modes:
        scores = [r["by_mode"][mode] for r in rows]
        totals[mode] = dict(full=sum(s["full"] for s in scores), public=sum(s["public"] for s in scores),
                            novel_passed=sum(s["novel_matches"] for s in scores),
                            public_passed=sum(s["public_matches"] for s in scores),
                            valid=sum(s["status"] in ("applied", "unchanged", "baseline") for s in scores),
                            statuses=dict(Counter(s["status"] for s in scores)))
    primary = pair(rows, "contrastive", "recent")
    contrasts = {}
    for a,b in (("contrastive","recent"), ("contrastive","first_failure"),
                ("contrastive","empty"), ("contrastive","full"), ("first_failure","recent")):
        diff = [r for r in rows if r["selected"][a] != r["selected"][b]]
        contrasts[f"{a}/{b}"] = dict(all=pair(rows,a,b), distinct_inputs=pair(diff,a,b),
                                    different_models_edits=sum(r["by_mode"][a]["source_sha"] != r["by_mode"][b]["source_sha"] for r in rows))
    physical = [ans for d in decisions.values() for ans in d["calls"].values()]
    report = dict(n=len(rows), official_unscorable=sum(r["unscorable"] for r in rows), primary=primary,
                  suite_assert_nodes=sum(r["assert_nodes"] for r in rows),
                  direct_assert_nodes=sum(r["literal_nodes"] for r in rows),
                  novel_assert_nodes=sum(r["novel_nodes"] for r in rows),
                  public_total=sum(r["public_total"] for r in rows), totals=totals, contrasts=contrasts,
                  physical_calls=len(physical), logical_calls=len(rows)*len(MODES),
                  transport_failures=sum(bool(a["transport_errors"]) for a in physical),
                  tokens_input=sum(a["n_input"] for a in physical),
                  tokens_output=sum(a["n_output"] for a in physical),
                  measured_completion_seconds=round(sum(a["elapsed_s"] or 0 for a in physical),3))
    return rows, report


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    rows, results = evaluate()
    if args.verify:
        assert rows == read("case-results.json.gz") and results == read("results.json")
    else:
        write("case-results.json.gz", rows)
        write("results.json", results)
    print(json.dumps(results, ensure_ascii=True))
