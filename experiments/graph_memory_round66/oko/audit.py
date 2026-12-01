"""Independent check of benchmark metrics and repository-level sensitivity."""
import argparse
import ast
from collections import defaultdict
from fractions import Fraction
import itertools
from math import isclose
from pathlib import Path
from urllib.request import urlopen
from replay import EXP, HERE, METRICS, METHODS, originals, read, save, sha256

SCORER = Path("D:/CodexResearch/x20-r63-codenib-input/baseline.py")
SOURCE_HASH = "5a82f9a087eb90f9ada2ad6b6047fe8b9781b013749f3d176b1cbdbe7b7f05d1"


def main(verify):
    if SCORER.exists():
        raw = SCORER.read_bytes()
    else:
        url = ("https://raw.githubusercontent.com/eyuansu62/agent-retrieval-bench/"
               "07014c986f3deadb1548c62b32c0ffbe6a81465d/src/agent_retrieval_bench/baseline.py")
        with urlopen(url, timeout=30) as response:
            raw = response.read()
    assert sha256(raw).hexdigest() == SOURCE_HASH
    keep = [n for n in ast.parse(raw).body if isinstance(n, ast.FunctionDef)
            and n.name in {"recall_at", "reciprocal_rank"}]
    scope = {}
    exec(compile(ast.Module(keep, type_ignores=[]), SCORER.name, "exec"),scope)
    cases = read(HERE / "per-query.json.gz")
    ranks = read(HERE / "ranks.json.gz")
    canonical = read(EXP / "graph_memory_round63/codenib/source_audit/canonical.json.gz")
    diff = defaultdict(Fraction)
    checked = 0
    for run,panel in enumerate(ranks):
        for row in originals(run):
            q = row["sample_id"]
            gold = set(canonical[q]["gold_files"])
            files = row["ranked_files"]
            receipt = cases[q]["runs"][run]
            delta = 0
            for method in METHODS:
                order = [files[i] for i in panel[q][method]] + files[20:]
                result = {"Recall@5":scope["recall_at"](gold,order,5),
                          "Recall@20":scope["recall_at"](gold,order,20),
                          "MRR":scope["reciprocal_rank"](gold,order),
                          "Hit@5":int(bool(gold.intersection(order[:5])))}
                assert result == receipt[method]
                checked += len(METRICS)
                if method in ("native","content"):
                    sign = 1 if method == "content" else -1
                    delta += sign * len(gold.intersection(order[:5]))
            diff[row["repo"]] += Fraction(delta, 3 * len(gold))
    nonzero = [d for d in diff.values() if d]
    # Finite-sample sensitivity for the query-weighted primary difference.
    units = [v for v in nonzero]
    observed = abs(sum(units))
    extreme = sum(abs(sum(sign*v for sign,v in zip(signs,units))) >= observed
                  for signs in itertools.product((-1,1), repeat=len(units)))
    deltas = {k:float(v / 345) for k,v in sorted(diff.items())}
    assert isclose(sum(deltas.values()),read(HERE / "results.json")["contrasts"]["content-native"]["Recall@5"]["delta"])
    out = dict(official_metrics_checked=checked,official_scorer_sha256=SOURCE_HASH,
               projects=len(diff),projects_with_nonzero_delta=len(nonzero),gaining_projects=sum(d>0 for d in nonzero),
               losing_projects=sum(d<0 for d in nonzero),two_sided_sign_flip_p=extreme/2**len(units),
               repo_contributions=deltas)
    save("audit.json",out,verify)
    print({k:v for k,v in out.items() if k != "repo_contributions"})


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    main(parser.parse_args().verify)
