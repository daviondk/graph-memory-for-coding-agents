"""Fetch only released hand-offs, two anchor sources and direct import-existence observations."""
import ast
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
from pathlib import PurePosixPath
import re
import threading
import time
from urllib.parse import quote

import requests
from replay import ROOT, digest, lexical, save, tokens

REV = "d1704ac22bd5ba4e39e29dbf27744bf5bfc6008e"
UP = f"https://raw.githubusercontent.com/CodeAssureLabs/subsystem-agents-localization/{REV}/"
ALLOW = set("""757fcf46 c8996ecc 30bc73a1 7c8dc180 1351c59f 3f7db6bb fdbc0d8f 798a5825 322d7a46
25858f9f b4f7c185 6fdbbeee f8cc11d9 d109cc7e 46e6839e bedc9f7f 96b99780 70248f25 fcfa069a
0fc6d110 fd6790fe f631cd44 54bcdc1e 394bfaed ef5ba1a0 0b621cb0 c09e1439 cf06f4e3 52708364""".split())
META = "a62dc9efa1c040272c9f3f6e92964c90a0d9009efd11e4c3cc3704f8ffdf50d1"
RUNS = ["9db83f47e306fca4ab0c6bc244728ef74e8b16247e1962523bf7d1cba21e25f5",
        "d0d009de58f245b1a9dfcf1eba77410a5dd2e3170bb7fb9f481822bb245efd8f",
        "7207e4b31adb05a78c719c7e0eaf14c7be62c17b91ba420890a00b42a4c5f801"]
CLIENT = threading.local()


def get(method, url):
    if not hasattr(CLIENT, "session"):
        CLIENT.session = requests.Session()
    for attempt in range(5):
        try:
            res = CLIENT.session.request(method, url, timeout=(8, 24))
            if res.status_code in (200, 404):
                return res
            res.raise_for_status()
        except requests.RequestException:
            if attempt == 4:
                raise
            time.sleep(2**attempt)
    raise RuntimeError(url)


def artifact(path, sha):
    raw = get("GET", UP+path).content
    assert digest(raw) == sha
    return map(json.loads, raw.splitlines())


def safe_path(s):
    f = PurePosixPath(s)
    return bool(s) and not f.is_absolute() and ".." not in f.parts and "\\" not in s


def raw_url(repo, base, path):
    assert safe_path(path) and re.fullmatch("[0-9a-f]{40}", base)
    return f"https://raw.githubusercontent.com/{repo}/{base}/" + quote(path, safe="/")


def modules(parsed, filename, project):
    out = set()
    for node in ast.walk(parsed):
        if isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            parts = []
            if node.level:
                pkg = list(PurePosixPath(filename).parent.parts)
                if len(pkg) < node.level:
                    continue
                parts = pkg[:len(pkg)-node.level+1]
            if node.module:
                parts += node.module.split(".")
            if parts:
                base = ".".join(parts)
                out.add(base)
                out.update(base+"."+alias.name for alias in node.names if alias.name.isidentifier())
    return {m.removesuffix(".__init__") for m in out if m.split(".")[0] == project}


@lru_cache(maxsize=None)
def scan(repo, base, path):
    if not safe_path(path) or not path.endswith(".py"):
        return None, set()
    r = get("GET", raw_url(repo, base, path))
    if r.status_code != 200:
        return None, set()
    try:
        tree = ast.parse(r.content)
    except (ValueError, SyntaxError):
        return None, set()
    return digest(r.content), modules(tree, path, repo.split("/")[-1])


def possible(module):
    p = module.replace(".", "/")
    return (p+"/__init__.py", p+".py")


@lru_cache(maxsize=None)
def resolve(repo, base, module):
    for p in possible(module):
        if get("HEAD", raw_url(repo, base, p)).status_code == 200:
            return p
    return None


def best_four(repo, base, mods, terms, proposed):
    # A path's best possible lexical rank provides an exact early-stop certificate.
    # No unchecked candidate can enter either retained pool once the bound is met.
    def key(path):
        return (-lexical(path, terms), path)
    options = [(min(key(p) for p in possible(m)), m) for m in mods]
    result = []
    for lower, m in sorted(options):
        if len(result) >= 4 and lower >= key(result[3]):
            break
        p = resolve(repo, base, m)
        if p and p not in proposed:
            result = sorted(result+[p], key=key)[:4]
    return result


def make_row(item):
    meta, run, ranking = item
    k, repo, base, terms = meta
    row = {"id": k, "repo": repo, "base": base, "terms": sorted(terms), "run": run,
           "ranking": ranking, "anchors_ok": False, "source_sha": [], "imports_a": [], "imports_c": []}
    if len(ranking) < 3:
        return row
    a, left = scan(repo, base, ranking[0])
    c, right = scan(repo, base, ranking[2])
    row["source_sha"] = [a, c]
    if not (a and c):
        return row
    row["anchors_ok"] = True
    row["imports_a"] = best_four(repo, base, left-right, terms, set(ranking))
    row["imports_c"] = best_four(repo, base, right-left, terms, set(ranking))
    return row


def main():
    allowed = []
    for r in artifact("baselines/scripts/data_105.jsonl", META):
        key = r["instance_id"]
        if r["repo"] in ("internetarchive/openlibrary", "qutebrowser/qutebrowser") and key.split("-")[1][:8] in ALLOW:
            allowed.append((key, r["repo"], r["base_commit"], tokens(r["problem_statement"])))
    assert len({v[0] for v in allowed}) == len(allowed) == len(ALLOW) == 29
    work = []
    for run, sha in enumerate(RUNS, 1):
        ranks = {r["instance_id"]: list(dict.fromkeys(r["found_files"])) for r in
                 artifact(f"baselines/results/locagent/run{run}/merged_loc_outputs_mrr.jsonl", sha)}
        work.extend((meta, run, ranks.get(meta[0], [])) for meta in allowed)
    with ThreadPoolExecutor(max_workers=10) as pool:
        rows = list(pool.map(make_row, work))
    rows.sort(key=lambda r: (r["id"], r["run"]))
    result = {"release_sha": REV, "metadata_sha256": META, "ranking_source_sha256": RUNS,
              "projection_sha256": save("inputs.jsonl.gz", rows), "task_runs": len(rows),
              "unique_verified_source_files": len({(r["repo"],r["base"],p) for r in rows
                                                   for p in r["source_sha"] if p})}
    (ROOT/"source_manifest.json").write_text(json.dumps(result, indent=2)+"\n")
    print(result, flush=True)


if __name__ == "__main__":
    main()
