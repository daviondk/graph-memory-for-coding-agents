"""Network-only fixture acquisition. Store anonymous sibling features and hashes; never execute project code."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1, sha256
import json
from pathlib import PurePosixPath
import sys
import tarfile
import time
from urllib.parse import quote
import polars as pl
import requests
from imports import project
from shared import EXP, HERE, PANEL, R72, VER, anon, read, roster, safe, save, sig, task
sys.path.insert(0, str(R72 / "native"))
from cohort import S3
from extract import native_nodes, parts, retrieval, target
from alt_extract import log_projection


def trace_job(entry):
    family, row, expected = entry
    def load():
        with requests.get(S3 + quote(row["key"]), timeout=(7, 45),
                          headers={"If-Match": '"' + row["etag"] + '"'}) as reply:
            reply.raise_for_status()
            raw = reply.content
        assert len(raw) == row["bytes"] and sha256(raw).hexdigest() == expected
        if family == "moatless":
            files, targets = set(), []
            stats = Counter()
            for _, _, n in native_nodes(json.loads(raw)):
                steps = parts(n)
                files.update(retrieval(n, steps, stats))
                y = target(steps, stats)
                if y:
                    files.add(y[1])
                    targets.append(y)
        else:
            sections, _ = log_projection(raw)
            files = {f for s in sections for n in s["nodes"] for f in n["fs"]}
            targets = [n["y"] for s in sections for n in s["nodes"] if n["y"]]
            files.update(y[1] for y in targets)
        aliases = sorted(files, key=lambda p: sha256(("R71-tree|"+p).encode()).hexdigest())
        opens = {p for k, p in targets if k == "read" and safe(p)}
        return aliases, opens
    (aliases, opens), status = retry(load, ([], set()))
    return family, row["id"], aliases, opens, status


def retry(fn, default):
    for attempt in range(3):
        try:
            return fn(), "ok"
        except (requests.RequestException, OSError, tarfile.TarError, EOFError) as err:
            if attempt == 2:
                return default, type(err).__name__
            time.sleep(.4 * (attempt+1))


def checkout_job(entry):
    q, repo, commit, opens = entry
    if not opens:
        return q, {}, dict(status="no_required_python_anchor", bytes_received=0, requested=0)
    dirs = {str(PurePosixPath(p).parent) for p in opens}
    def fetch():
        present = defaultdict(set)
        bodies = {}
        # Streaming the pinned archive is solely the offline fixture transport.
        # Retain only filenames directly inside the requested folders and the requested anchor bodies.
        url = f"https://codeload.github.com/{repo}/tar.gz/{commit}"
        with requests.get(url, stream=True, timeout=(10, 70)) as response:
            response.raise_for_status()
            with tarfile.open(fileobj=response.raw, mode="r|gz") as archive:
                for member in archive:
                    archive.members.clear()
                    if not member.isfile() or not member.name.endswith(".py") or "/" not in member.name:
                        continue
                    prefix, p = member.name.split("/", 1)
                    assert prefix.endswith("-"+commit)
                    d = str(PurePosixPath(p).parent)
                    if d in dirs and safe(p):
                        present[d].add(p)
                    if p in opens:
                        with archive.extractfile(member) as f:
                            bodies[p] = f.read()
            nbytes = response.raw.tell()
        by_anchor = {}
        for p, b in bodies.items():
            features, parsed = project(p, b, present[str(PurePosixPath(p).parent)])
            by_anchor[anon(p)] = dict(candidates=features, ast=parsed, n_bytes=len(b),
                                      blob_sha1=sha1(f"blob {len(b)}\0".encode()+b).hexdigest(),
                                      sha256=sha256(b).hexdigest())
        return by_anchor, nbytes
    (data, size), status = retry(fetch, ({}, 0))
    return q, data, dict(status=status, requested=len(opens), bytes_received=size)


def main():
    rs = roster()
    sources = read(PANEL / "sources.json.gz")
    assert sig(VER) == read(PANEL / "roster.json.gz")["verified_sha"]
    commits = dict(pl.read_parquet(VER, columns=["instance_id", "base_commit"]).iter_rows())
    traces = []
    issues = {}
    out = {}
    for family, rows in rs.items():
        by_id = {s["id"]: s for s in sources[family]}
        out[family] = {}
        for r in rows:
            q = r["id"]
            src = by_id[q]
            digest = src.get("raw_sha256", src.get("sha"))
            assert len(digest) == 64 and len(commits[q]) == 40
            traces.append((family, r, digest))
            issues[q] = r["repo"]
            out[family][task(q)] = dict(trace_sha256=digest, commit=commits[q])
    opens = defaultdict(set)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for family, q, names, targets, status in pool.map(trace_job, traces):
            hashes = [anon(p) for p in names]
            assert len(hashes) == len(set(hashes))
            out[family][task(q)].update(trace_status=status, alias=hashes,
                                         python_reads=sorted(anon(p) for p in targets))
            opens[q].update(targets)
    print("traces", {f:dict(Counter(v["trace_status"] for v in rows.values())) for f,rows in out.items()}, flush=True)
    save(HERE / "aliases.json.gz", out)
    static, access = {}, {}
    jobs = [(q, repo, commits[q], opens[q]) for q, repo in issues.items()]
    with ThreadPoolExecutor(max_workers=5) as pool:
        for q, tree, status in pool.map(checkout_job, jobs):
            static[task(q)] = tree
            access[task(q)] = status
    save(HERE / "neighbours.json.gz", static)
    save(HERE / "access.json", access)
    print("snapshots", dict(Counter(r["status"] for r in access.values())), "bytes",
          sum(r["bytes_received"] for r in access.values()), "anchors", sum(map(len, static.values())))


if __name__ == "__main__":
    main()
