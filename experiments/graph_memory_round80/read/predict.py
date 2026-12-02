"""Reproduce the additive policies from scoped, pre-fix observations."""
import argparse
import ast
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1, sha256
from pathlib import Path, PurePosixPath
import sys
from time import sleep
from urllib.parse import quote

import requests

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
STRONG = EXP / "graph_memory_round79/feedback/strong"
sys.path.insert(0, str(STRONG))
import sets as archived

previous = archived.previous
load = previous.load
save = previous.save
KINDS = ("SRC", "PR_EXIST")
PANELS = ("coordinator", "imports")
ARMS = ("base", "history", "current", "confirmed", "current_matched", "current_prefer_history")
INPUTS = [STRONG / f for f in ("inputs.json.gz", "predictions.json.gz", "scope.json.gz", "seal.json", "sets.py")]
INPUTS += [previous.HERE / "forecast.py", previous.SOURCES[3]]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def data():
    sigs = load(STRONG / "seal.json")
    for path in INPUTS:
        if path.name != "seal.json":
            assert digest(path) == sigs[path.relative_to(EXP).as_posix()]
    calendar = {r["id"]: r for r in load(previous.SOURCES[3])["rows"]}
    raw = {(r["id"], r["run"], r["method"]): r for r in load(STRONG / "inputs.json.gz")
           if r["method"] in {"codex", "ds_nospawn"}}
    historic = {(r["id"], r["run"], r["kind"]): r for r in load(STRONG / "predictions.json.gz")
                if r["method"] == "codex"}
    assert len(calendar) == 29 and len(raw) == len(historic) == 29 * 3 * 2
    assert all(raw[t, j, "codex"]["run_commit"] == calendar[t]["base"] for t in calendar for j in (1, 2, 3))
    return calendar, raw, historic, load(STRONG / "scope.json.gz")


def get(url):
    for retry in range(4):
        try:
            response = requests.get(url, timeout=40, headers={"User-Agent": "codex-graph-memory-base-import-study"})
            response.raise_for_status()
            return response
        except requests.RequestException:
            if retry == 3:
                raise
            sleep(1 + 2 * retry)


def import_paths(path, source, paths):
    """Resolve syntactic Python dependencies only; source is never executed."""
    nodes = ast.walk(ast.parse(source, filename=path))
    folder = list(PurePosixPath(path).parent.parts)
    modules = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            modules.update(a.name.replace(".", "/") for a in node.names)
        if isinstance(node, ast.ImportFrom):
            if node.level > len(folder):
                continue
            prefix = folder[:len(folder) - node.level + 1] if node.level else []
            if node.module:
                prefix = prefix + node.module.split(".")
                modules.add("/".join(prefix))
            for alias in node.names:
                if alias.name != "*":
                    modules.add("/".join(prefix + alias.name.split(".")))
    alternatives = {name + ending for name in modules for ending in (".py", "/__init__.py")}
    return sorted(alternatives.intersection(paths) - {path})


def collect():
    calendar, raw, _, scope = data()
    source_rule = archived.author_functions()["is_source"]

    def tree_record(task):
        item = calendar[task]
        repo, base = item["repo"], item["base"]
        response = get(f"https://api.github.com/repos/{repo}/git/trees/{base}?recursive=1")
        tree = response.json()
        assert tree["truncated"] is False
        blobs = {e["path"]: e for e in tree["tree"] if e["type"] == "blob" and e["mode"] in ("100644", "100755")}
        observed = {p for rep in (1, 2, 3) for m in ("codex", "ds_nospawn")
                    for p in raw[task, rep, m]["files"]}
        safe_py = {p for p in blobs if p.endswith(".py") and source_rule(p)}
        anchors = {p for rep in (1, 2, 3) for p in raw[task, rep, "codex"]["files"]
                   if p in safe_py and scope[p]}
        record = {"repo": repo, "base": base, "tree": tree["sha"], "tree_bytes": len(response.content),
                  "tree_entries": len(tree["tree"]), "present": sorted(observed & blobs.keys()), "anchors": {}}
        for path in sorted(anchors):
            raw_url = f"https://raw.githubusercontent.com/{repo}/{base}/" + quote(path, safe="/")
            source = get(raw_url).content
            blob = blobs[path]
            git_id = sha1(b"blob " + str(len(source)).encode() + b"\0" + source).hexdigest()
            assert git_id == blob["sha"] and len(source) == blob["size"]
            try:
                links = import_paths(path, source, safe_py)
                status = "parsed"
            except (ValueError, SyntaxError):
                links, status = [], "parse_error"
            record["anchors"][path] = {"blob": git_id, "bytes": len(source), "status": status, "imports": links}
        return task, record

    with ThreadPoolExecutor(max_workers=5) as pool:
        records = dict(pool.map(tree_record, sorted(calendar)))
    save(HERE / "base-read.json.gz", records, False)


def proximity(path, original):
    dirs = PurePosixPath(path).parent.parts
    maximum = 0
    for anchor in original:
        depth = 0
        for left, right in zip(dirs, PurePosixPath(anchor).parent.parts):
            if left != right:
                break
            depth += 1
        maximum = max(maximum, depth)
    return maximum


def replay(verify):
    calendar, raw, historic, scope = data()
    receipts = load(HERE / "base-read.json.gz")
    assert set(receipts) == set(calendar)
    rows = []
    for (task, run, kind), old in sorted(historic.items()):
        record = receipts[task]
        assert (record["repo"], record["base"]) == (calendar[task]["repo"], calendar[task]["base"])
        original = set(old["original"])
        codex = set(raw[task, run, "codex"]["files"])
        allowed = lambda p: kind == "PR_EXIST" or scope[p]
        assert original == {p for p in codex if allowed(p)}
        proposal = old["policies"]["outcome"]["edge"]
        history = proposal["swap"][1] if proposal["swap"] else None
        if history:
            assert history not in original and proposal["probes"][-1] == [history, 200]
        companion = raw[task, run, "ds_nospawn"]
        same = companion["run_commit"] == record["base"]
        present = set(record["present"])
        current = {p for p in companion["files"] if same and allowed(p) and p in present} - original
        anchors = original & record["anchors"].keys()
        structural = Counter()
        for path in anchors:
            structural.update(set(record["anchors"][path]["imports"]) - original)
        for panel, candidates in (("coordinator", dict.fromkeys(current, 1)), ("imports", structural)):
            ranked = sorted(candidates, key=lambda p: (-candidates[p], -proximity(p, original), previous.stable(p)))
            first = ranked[0] if ranked else None
            confirmed = history if history in candidates else None
            choices = dict(base=None, history=history, current=first, confirmed=confirmed,
                           current_matched=first if confirmed else None, current_prefer_history=confirmed or first)
            assert all(p is None or p not in original for p in choices.values())
            assert bool(choices["current_matched"]) == bool(confirmed)
            assert bool(choices["current_prefer_history"]) == bool(first)
            rows.append(dict(id=task, run=run, kind=kind, panel=panel, original=sorted(original),
                             eligible=ranked, extra=choices, coordinator_same_base=same))
    assert len(rows) == 29 * 3 * 2 * 2
    save(HERE / "predictions.json.gz", rows, verify)
    paths = INPUTS + [HERE / p for p in ("PROTOCOL_RU.md", "predict.py", "base-read.json.gz", "predictions.json.gz")]
    seal = {p.relative_to(EXP).as_posix(): digest(p) for p in paths}
    save(HERE / "seal.json", seal, verify)
    print("Predictions", len(rows), "base trees", len(receipts))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect", action="store_true", help="Fetch exact-base trees and projected import evidence")
    cli.add_argument("--verify", action="store_true", help="Replay from the frozen source receipts")
    args = cli.parse_args()
    assert not (args.collect and args.verify)
    if args.collect:
        collect()
    replay(args.verify)
