"""Fetch only target identity columns, tree metadata, and the bounded declared source files."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
REV = "11164976b4f920cdb0d0cd570ca572e49acea1e8"
DATASET = "Tongyi-ConvAI/VibeMemBench"
FILE_LIMIT = 512 * 1024
TOTAL_LIMIT = 24 * 1024 * 1024
TARGET_SHA = "22238743ca143276e3ff4616f569b3921c42945bfee1a6aa8fa376a02feebb98"
GIT_DATA = f"https://huggingface.co/datasets/{DATASET}/resolve/{REV}/"
TREE_URL = f"https://huggingface.co/api/datasets/{DATASET}/tree/{REV}/history?recursive=true&limit=1000"
BASE = Path(os.environ.get("VIBE_BENCHMARK", "D:/CodexResearch/x20-official-vibe/VibeMemBench/benchmark"))

def sha(data):
    return hashlib.sha256(data).hexdigest()

def compress(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=True,separators=(",",":")).encode()
    return gzip.compress(raw, compresslevel=9, mtime=0)

def stored(name):
    return json.loads(gzip.decompress((HERE/name).read_bytes()))

def web():
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    session = requests.Session()
    retry = Retry(total=3, backoff_factor=.25, status_forcelist=(429,500,502,503,504))
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session

def numeric_id(issue):
    return int(issue.rsplit("-",1)[1])

def manifest():
    import polars as pl
    target_table = BASE / "test.parquet"
    assert sha(target_table.read_bytes())==TARGET_SHA
    targets = sorted(pl.read_parquet(target_table, columns=["repo","instance_id"]).iter_rows())
    refs = []
    url = TREE_URL
    with web() as session:
        while url:
            r=session.get(url,timeout=35)
            r.raise_for_status()
            for item in r.json():
                if item["type"]!="file":
                    continue
                path = item["path"]
                lang,slug,issue,basename = path.split("/")[1:]
                assert basename==issue+".traj.json" and issue.casefold().startswith(slug.casefold()+"-")
                numeric_id(issue)
                refs.append([path,item["size"],item["oid"],item.get("lfs",{}).get("oid")])
            url = r.links.get("next",{}).get("url")
    assert len({r[0] for r in refs})==len(refs)
    return dict(revision=REV, targets=targets, items=sorted(refs))

def select(doc):
    by_repo = {}
    mapping = {}
    for item in doc["items"]:
        _,lang,repo,key,name = item[0].split("/")
        assert key not in mapping
        mapping[key] = item
        by_repo.setdefault(repo.casefold(),[]).append(key)
    target_ids = {t.casefold() for repo,t in doc["targets"]}
    rows = {}
    for repo,target in doc["targets"]:
        prior=sorted((c for c in by_repo.get(repo.replace("/","__").casefold(),[]) if numeric_id(c)<numeric_id(target)),key=numeric_id,reverse=True)
        allowed=[p for p in prior if p.casefold() not in target_ids]
        rows[target]={"repo":repo,"prior":len(prior),"removed_target_ids":len(prior)-len(allowed),"chosen":allowed[:2]}
    candidates={key for r in rows.values() for key in r["chosen"]}
    eligible=sorted((k for k in candidates if mapping[k][1] is not None and 0<=mapping[k][1]<=FILE_LIMIT),key=lambda k:sha(("vibe74/"+mapping[k][0]).encode()))
    admitted=[]
    total=0
    for key in eligible:
        if total+mapping[key][1]<=TOTAL_LIMIT:
            admitted.append(key)
            total+=mapping[key][1]
    return rows, mapping, admitted

def read_history(item, size_limit=FILE_LIMIT, offline=False):
    path,size,oid,lfs=item
    assert size<=size_limit
    local=BASE/path
    if local.is_file():
        blob=local.read_bytes()
    else:
        if offline:
            raise FileNotFoundError(path)
        with web() as s:
            with s.get(GIT_DATA+quote(path),timeout=30,stream=True) as resp:
                resp.raise_for_status()
                blob=resp.raw.read(size+1,decode_content=True)
    assert len(blob)==size
    if lfs:
        assert sha(blob)==lfs
    else:
        assert hashlib.sha1(b"blob "+str(size).encode()+b"\x00"+blob).hexdigest()==oid
    return json.loads(blob),sha(blob)
