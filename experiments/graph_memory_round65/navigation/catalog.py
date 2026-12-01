"""Download compact path inventories at official base SHAs. No file contents or source archives."""
import argparse
import concurrent.futures
import gzip
import hashlib
import json
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path("D:/CodexResearch/x20-swe-context")
DEFAULT_CACHE = Path("D:/CodexResearch/x20-r65-navigation")
EXPERIENCE = "SWEContextBench_Lite_Experience.parquet"
HF_SHA = "7a21f37b8bc179c7db5beeb14e88ac538ba283455c776e6b2535bbfb6e3551b4"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def packed(obj):
    return gzip.compress(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(), mtime=0)


def get(url):
    req = urllib.request.Request(url, headers={"Accept":"application/json", "Accept-Encoding":"gzip", "User-Agent":"file-tree-research/1.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                raw = res.read(12*1024*1024 + 1)
                if len(raw) > 12*1024*1024:
                    raise ValueError("JSON response too large")
                if res.headers.get("content-encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw)
        except (OSError,ValueError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (403,404,429):
                raise
            if attempt == 2:
                raise
            time.sleep(attempt+1)


def files_url(repo, base):
    return f"https://github.com/{repo}/tree-list/{base}"


def rest_url(repo, base):
    return f"https://api.github.com/repos/{repo}/git/trees/{base}?recursive=1"


def canonical(repo, base):
    result = get(rest_url(repo, base))
    if result.get("truncated") is not False:
        raise ValueError("incomplete recursive tree")
    items = result["tree"]
    return sorted(item["path"] for item in items if item["type"]=="blob"), {item["path"] for item in items if item["type"]=="commit"}


def list_paths(repo, base):
    vals = get(files_url(repo, base))["paths"]
    if not vals or not all(isinstance(p, str) and p and not p.startswith("/") and ".." not in p.split("/") for p in vals):
        raise ValueError("invalid paths")
    if len(set(vals)) != len(vals):
        raise ValueError("duplicate paths")
    return sorted(vals)


def repos_and_tasks():
    import pyarrow.parquet as pq
    source = DATA / EXPERIENCE
    assert digest(source.read_bytes()) == HF_SHA
    return pq.read_table(source, columns=["repo","base_commit","instance_id"]).to_pylist()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    args = parser.parse_args()
    cache = args.cache
    cache.mkdir(parents=True, exist_ok=True)
    by_repo = defaultdict(set)
    for row in repos_and_tasks():
        by_repo[row["repo"]].add(row["base_commit"])
    audit = {}
    chosen = {repo:min(s, key=lambda x:digest((repo+"/"+x).encode())) for repo,s in by_repo.items()}

    def inspect(pair):
        repo, base = pair
        dest = cache / (base + ".audit.json")
        if dest.exists():
            return repo, json.loads(dest.read_bytes())
        out = dict(repo=repo, base=base, tree_list=files_url(repo,base), rest=rest_url(repo,base))
        try:
            blobs, links = canonical(repo, base)
            current = set(list_paths(repo,base))
            out.update(absent=len(set(blobs)-current), extra_except_links=len(current-set(blobs)-links),
                       tree_list_count=len(current), blob_count=len(blobs), gitlinks=len(links), gitlinks_in_listing=len(links & current))
            (cache/(base+".verified.gz")).write_bytes(packed(blobs))
            out["rest_only"] = bool(out["absent"] or out["extra_except_links"] or out["gitlinks_in_listing"])
            dest.write_text(json.dumps(out),encoding="utf8")
        except (OSError, ValueError, KeyError) as exc:
            out.update(rest_only=True, error=str(exc))
        return repo,out

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for repo, res in pool.map(inspect,sorted(chosen.items())):
            audit[repo] = res
    print("Repository audits", [(repo,v.get("rest_only"),v.get("error")) for repo,v in audit.items()], flush=True)

    def download(pair):
        repo, base = pair
        use_rest = audit[repo]["rest_only"]
        url = rest_url(repo,base) if use_rest else files_url(repo,base)
        dest = cache / (base+".paths.gz")
        mode = "rest" if use_rest else "tree_list"
        marker = cache/(base+".kind")
        record = dict(repo=repo,base=base,url=url,source=mode)
        try:
            if not (dest.is_file() and marker.is_file() and marker.read_text()==mode):
                checked = cache/(base+".verified.gz")
                if checked.is_file():
                    dest.write_bytes(checked.read_bytes())
                else:
                    paths = canonical(repo,base)[0] if use_rest else list_paths(repo,base)
                    dest.write_bytes(packed(paths))
                marker.write_text(mode,encoding="utf8")
            blob = dest.read_bytes()
            paths = json.loads(gzip.decompress(blob))
            record.update(paths=len(paths), representation_sha256=digest(blob), list_sha256=digest("\n".join(paths).encode()), cached_bytes=len(blob))
        except (OSError,ValueError,KeyError) as exc:
            record["error"] = str(exc)
        return record

    tasks = sorted((repo, base) for repo,s in by_repo.items() for base in s)
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        records = list(pool.map(download, tasks))
    out = dict(repo_checks=audit, catalogs=records)
    (HERE/"catalogs.json.gz").write_bytes(packed(out))
    print("Catalogs",sum("paths" in r for r in records),"/",len(records),"bytes cached",sum(r.get("cached_bytes",0) for r in records),flush=True)


if __name__ == "__main__":
    main()
