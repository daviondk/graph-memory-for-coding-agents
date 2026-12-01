"""Replay both experiments through the byte-pinned, unchanged upstream pack_files on archive texts."""
import argparse
import ast
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import re
from urllib.request import urlopen

from cost_evaluate import THRESHOLDS
from cost_rank import select_bodies
from evaluate import BUDGETS, labels
from prepare import BENCH, HERE, RETRIEVERS, author_rows, digest, read, write

PIN = "9e4d68937f29d5967afd62f4f6a24c1478298133"
SOURCE_SHA = "83aa1fd4729d2ce9f452ed41ed442213d7078e0ea3535438408c509f84d482c3"
SOURCE_URL = f"https://raw.githubusercontent.com/eyuansu62/agent-retrieval-bench/{PIN}/src/agent_retrieval_bench/bcy_curve.py"


def author_packer(source):
    assert digest(source) == SOURCE_SHA
    tree = ast.parse(source.read_bytes(), str(source))
    extracted = []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            extracted.append(node)
        if isinstance(node, ast.Assign) and node.targets[0].id in ("TOKEN_RE","DEFAULT_COVERAGE_THRESHOLDS"):
            extracted.append(node)
        if isinstance(node, ast.FunctionDef) and node.name in ("pack_files","count_tokens"):
            extracted.append(node)
    assert len(extracted) == 5
    namespace = {"re":re}
    exec(compile(ast.Module(extracted, type_ignores=[]), str(source), "exec"), namespace)
    namespace["count_tokens"] = lru_cache(maxsize=16384)(namespace["count_tokens"])
    return namespace["pack_files"]


class Corpus:
    def __init__(self, texts):
        self.texts = texts

    def file_text(self, repo, base, path):
        return self.texts[base].get(path)


def audit(archive, source):
    pack = author_packer(source)
    details = author_rows(archive,labels)
    needed = defaultdict(set)
    for group in details.values():
        for row in group.values():
            needed[row["base"]].update(row["paths"])
    cache = Corpus(select_bodies(archive, needed))
    checks = {}
    for family, order_file, result_file in (
            ("history","ranked-indices.json.gz","per-query.json.gz"),
            ("cost","cost-ranked-indices.json.gz","cost-per-query.json.gz")):
        permutations, measured = (read(HERE/p) for p in (order_file,result_file))
        checks[family] = 0
        for q, by_source in permutations.items():
            for m, by_arm in by_source.items():
                reference = details[m][q]
                for a, indices in by_arm.items():
                    order = [reference["paths"][i-1] for i in indices]
                    assert len(set(order))==20
                    actual = measured[q]["scores"][m][a]
                    for budget in BUDGETS:
                        upstream = pack(reference["repo"],reference["base"],order,set(reference["gold"]),cache,budget,THRESHOLDS)
                        if family == "history":
                            assert upstream["bcy"] == actual[f"BCY@{budget}"]
                        else:
                            assert actual[f"PackedFiles@{budget}"] == upstream["packed_files"]
                            assert actual[f"UsedTokens@{budget}"] == upstream["used_tokens"]
                            for t in THRESHOLDS:
                                assert actual[f"BCY@{budget}:t{t}"] == upstream["bcy_by_min_content_tokens"][str(t)]
                        checks[family] += 1
    return dict(packer_sha256=SOURCE_SHA,commit=PIN,checks_by_query_source_arm_budget=checks,
                source_url=SOURCE_URL,query_count=len(details[RETRIEVERS[0]]),
                original_quantities="history: BCY; cost: BCY at 1/32/128, packed files and used tokens",
                status="all exact")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--archive",type=Path,default=BENCH)
    p.add_argument("--source",type=Path,default=BENCH.parent/"bcy_curve-9e4d689.py")
    p.add_argument("--verify",action="store_true")
    args = p.parse_args()
    if not args.source.exists():
        with urlopen(SOURCE_URL, timeout=30) as response:
            args.source.write_bytes(response.read())
    outcome = audit(args.archive,args.source)
    result = HERE/"author-audit.json"
    if args.verify:
        assert outcome==read(result)
    else:
        write(result,outcome)
    print(outcome["checks_by_query_source_arm_budget"], outcome["status"])
