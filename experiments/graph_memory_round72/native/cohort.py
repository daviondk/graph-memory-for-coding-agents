"""Choose trajectories from metadata alone, with an anonymous, label-free eligibility ledger."""
import gzip
import hashlib
import io
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.request import Request,urlopen

HERE=Path(__file__).resolve().parent
S3="https://swe-bench-submissions.s3.amazonaws.com/"
RELEASES=("lite/20241117_moatless_claude-3.5-sonnet-20241022","verified/20250611_moatless_claude-4-sonnet-20250514")
REPOS=("astropy/astropy","matplotlib/matplotlib","scikit-learn/scikit-learn","sphinx-doc/sphinx","sympy/sympy")
KNOWN={"astropy__astropy-12907","django__django-11039","scikit-learn__scikit-learn-13439","scikit-learn__scikit-learn-13779"}
UNSAFE=re.compile(r"\b(?:securit(?:y|ies)|exploit\w*|vulnerab\w*|cve(?:-\d+)?|attack\w*|injection|arbitrary (?:code|command) execution|denial[- ]of[- ]service|privilege escalation|auth(?:entication|orization) bypass|unsafe deserializ\w*)\b",re.I)
LITE="https://huggingface.co/datasets/princeton-nlp/SWE-bench_Lite/resolve/6ec7bb89b9342f664a54a6e0a6ea6501d3437cc2/data/test-00000-of-00001.parquet"
VER=Path("D:/CodexResearch/x20-round4-verified.parquet")


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def get(url,limit,extra=None):
    req=Request(url,headers={"User-Agent":"graph-memory-public-artifact-audit",**(extra or {})})
    with urlopen(req,timeout=18) as res:
        body=res.read(limit+1)
        assert len(body)<=limit, url
        return body,dict(res.headers.items())


def save(path,data):
    if path.suffix==".gz":
        body=json.dumps(data,sort_keys=True,separators=(",",":")).encode()
        raw=gzip.compress(body,mtime=0)
    else:
        raw=(json.dumps(data,sort_keys=True,indent=2)+"\n").encode()
    path.write_bytes(raw)


def read(path):
    body=path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)


def list_objects(rel):
    out=[]
    token=None
    while True:
        params={"list-type":2,"prefix":rel+"/trajs/","max-keys":1000}
        if token:
            params["continuation-token"]=token
        xml,_=get(S3+"?"+urllib.parse.urlencode(params),3_000_000)
        root=ET.fromstring(xml)
        out.extend(dict(key=x.findtext("{*}Key"),etag=x.findtext("{*}ETag").strip('"'),bytes=int(x.findtext("{*}Size")))
                   for x in root.findall("{*}Contents"))
        token=root.findtext("{*}NextContinuationToken")
        if not token:
            return out


def choose(ledger):
    roster=[]
    taken=set(KNOWN)
    for release in RELEASES:
        pools={}
        for repo in REPOS:
            selected=[r for r in ledger if r["release"]==release and r.get("repo")==repo and r["status"]=="eligible" and r["id"] not in taken]
            pools[repo]=sorted(selected,key=lambda r:sha(("R72-native|"+r["key"]).encode()))
        for i in range(4):
            for repo,group in pools.items():
                if i<len(group):
                    r=group[i]
                    assert r["id"] not in taken
                    taken.add(r["id"])
                    roster.append(r)
    return roster


def main():
    import polars as pl
    from collections import Counter
    lite_blob,_=get(LITE,10_000_000)
    verified=VER.read_bytes()
    tables=[]
    for b in (lite_blob,verified):
        tasks=pl.read_parquet(io.BytesIO(b),columns=["instance_id","repo","problem_statement"])
        tables.append({r["instance_id"]:(r["repo"],r["problem_statement"]) for r in tasks.iter_rows(named=True)})
    ledger=[]
    for rel,table in zip(RELEASES,tables):
        for r in list_objects(rel):
            r["release"]=rel
            match=re.fullmatch(re.escape(rel)+r"/trajs/([^/]+)/trajectory\.json",r["key"])
            t=match[1] if match else None
            if t:
                r["id"]=t
            if not t:
                why="not_complete_json"
            elif t in KNOWN:
                why="known_r71_task"
            elif r["bytes"]>1_500_000:
                why="byte_cap"
            elif t not in table:
                why="no_public_description"
            else:
                repo,question=table[t]
                r["repo"]=repo
                if repo not in REPOS:
                    why="out_of_scope_repo"
                elif not question.strip():
                    why="no_public_description"
                elif UNSAFE.search(question):
                    why="topic_filter"
                else:
                    why="eligible"
                    r["question_sha256"]=sha(question.encode())
            r["status"]=why
            ledger.append(r)
    picks=choose(ledger)
    save(HERE/"source-ledger.json.gz",ledger)
    save(HERE/"cohort.json",dict(roster=picks,n=len(picks),total_bytes=sum(r["bytes"] for r in picks),
         unique_ids=len({r["id"] for r in picks}),metadata_sha256={"lite":sha(lite_blob),"verified":sha(verified)},
         first_stage_status={k:dict(Counter(r["status"] for r in ledger if r["release"]==k)) for k in RELEASES},
         repo_counts={k:dict(Counter(r["repo"] for r in picks if r["release"]==k)) for k in RELEASES},ledger_sha256=sha((HERE/"source-ledger.json.gz").read_bytes())))
    print(len(picks),sum(r["bytes"] for r in picks),sha((HERE/"cohort.json").read_bytes()))


if __name__=="__main__":
    main()
