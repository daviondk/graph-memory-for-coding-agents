"""Hash-check fixed safe traces. Look only at R57 action classes and allowlisted search metadata."""
import argparse
from collections import Counter
import json
from pathlib import Path, PurePosixPath
import re
from common import HERE, R57, PROTOCOL, SEARCH, digest, read, write

CACHE = Path("D:/CodexResearch/x20-anchor-transfer/trajectories")
TOKEN = re.compile(r"[./A-Za-z0-9_+@-]{1,512}")
COUNT_LINE = re.compile(r"([./A-Za-z0-9_+@-]{1,512})\s+\(\d+\s+match(?:es)?\)")
EXTENSIONLESS = {"README","LICENSE","CONTRIBUTING","Makefile","Dockerfile","MANIFEST","AUTHORS"}


def inside(value, cwd, repo):
    """No guessing future editor addresses or using prior target equality to normalize results."""
    if not TOKEN.fullmatch(value) or value.endswith("/") or value in {".","/"}:
        return None
    address = PurePosixPath(value)
    if ".." in address.parts:
        return None
    # Only paths, not ordinary count/status lines.
    if "/" not in value and "." not in value and value not in EXTENSIONLESS:
        return None
    roots = (PurePosixPath("/testbed"), PurePosixPath("/" + repo.replace("/", "__")))
    if not address.is_absolute():
        if not isinstance(cwd,str):
            return None
        base = PurePosixPath(cwd)
        if cwd == ".":
            base = roots[0]
        if not base.is_absolute() and base.parts and base.parts[0] in {r.name for r in roots}:
            base = PurePosixPath("/") / base
        if ".." in base.parts or not base.is_absolute():
            return None
        address = base/address
    for root in roots:
        if address != root and address.is_relative_to(root):
            return str(address.relative_to(root))
    return None


def search_paths(step, kind, repo, counts):
    state = step.get("state")
    if isinstance(state, str):
        state = json.loads(state)
    cwd = (state or {}).get("working_dir")
    result = []
    for line in (step.get("observation") or "").splitlines():
        # No matching or storing query terms, file bodies or search snippets.
        line = line.strip()
        row = (TOKEN if kind == "find_file" else COUNT_LINE).fullmatch(line)
        if row:
            path = inside(row.group(0 if kind == "find_file" else 1), cwd, repo)
            if path is not None and path not in result:
                result.append(path)
    counts[kind+"_calls"] += 1
    counts[kind+"_nonempty"] += bool(result)
    counts[kind+"_returned"] += len(result)
    return result


def build(cache):
    assert digest(HERE/"PROTOCOL.md") == PROTOCOL
    seal = read(R57/"forecast-seal.json")
    assert all(digest(R57/f) == seal[f] for f in ("sources.json","prefixes.json.gz"))
    metadata = read(R57/"sources.json")["sources"]
    hashes = {(r["issue"],r["actor"]):r["sha256"] for r in metadata}
    traces, counts = [], Counter()
    for prior in read(R57/"prefixes.json.gz"):
        issue, actor, repo = (prior[k] for k in ("issue","actor","repo"))
        path = cache/actor/(issue+".json")
        assert digest(path) == hashes[issue,actor]
        steps = json.loads(path.read_bytes())["trajectory"]
        lookup = {}
        def key(name):
            return lookup.setdefault(name,len(lookup))
        events = []
        for old, step in zip(prior["events"], steps, strict=True):
            kind = old[0]
            if kind in SEARCH:
                result = search_paths(step,kind,repo,counts)
                events.append([kind,[key(p) for p in result]])
            elif len(old) == 3:
                events.append(["open" if kind == "open" else "window",key(old[1])])
            else:
                events.append(["other"])
        traces.append(dict(issue=issue,actor=actor,repo=repo,events=events))
    assert len(traces) == len(hashes) == 108
    return {"events.json.gz":traces,"projection.json":dict(projection_counts=counts,source_seal=digest(R57/"forecast-seal.json"),
            traces=len(traces),issues=len({t["issue"] for t in traces}),total_steps=sum(len(t["events"]) for t in traces))}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,default=CACHE)
    write(build(parser.parse_args().cache))
