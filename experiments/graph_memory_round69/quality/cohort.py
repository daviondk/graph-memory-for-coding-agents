"""Freeze a previously unseen roster using only public issue-side columns; never decode patches."""
import argparse
from collections import Counter,defaultdict
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import gzip
import json
import re
import sys
import urllib.request
import polars as pl

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round63/path_control"))
from rank import read,write
REV="babb27e45e072219195db7a744bbf0d3c1a36e56"
MONTHS=tuple(f"2025{m:02d}" for m in range(1,7))
EXTS={".json",".jsonl",".csv",".tsv",".md",".txt",".py",".yaml",".yml",".gz"}
MENTION=re.compile(r"[a-zA-Z0-9_./\\-]+\.py\b",re.I)
BLOCK=re.compile(r"\b(?:security|insecure|exploit(?:ation)?|vulnerab\w*|cve[- ]?\d*|malwar\w*|ransomware|xss|injection|auth(?:entication|orization) bypass|arbitrary (?:code|command) execution|sql injection|path traversal|penetration test|phishing|intrusion|attack(?:er)?s?)\b",re.I)

def digest(s):
    return sha256(s).hexdigest()

def words(s):
    return re.findall(r"[a-z0-9]+",re.sub(r"(?<=[a-z0-9])(?=[A-Z])"," ",s).lower())

def month_data(month,cols):
    u=f"https://huggingface.co/datasets/SWE-bench-Live/SWE-bench-Live/resolve/{REV}/data/{month}-00000-of-00001.parquet"
    with urllib.request.urlopen(u,timeout=60) as response:
        payload=response.read(5_000_001)
    assert len(payload)<=5_000_000
    return pl.read_parquet(BytesIO(payload),columns=cols).to_dicts(),digest(payload)

def exposure(terms):
    patterns=sorted(terms)
    # Aho-Corasick extracts only matched literals; retaining a short overlap covers read boundaries.
    matches=defaultdict(set);scanned=Counter();size=0
    for p in EXP.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in EXTS:
            continue
        rel=p.relative_to(EXP)
        if rel.parts[0].startswith("graph_memory_round") and rel.parts[0][len("graph_memory_round"):].isdigit() and int(rel.parts[0][len("graph_memory_round"):])>=69:
            continue
        if "__pycache__" in rel.parts:
            continue
        stream=gzip.open(p,"rb") if p.suffix.lower()==".gz" else p.open("rb")
        with stream:
            scanned[p.suffix.lower()]+=1
            buffer=b""
            while chunk:=stream.read(2*1024**2):
                size+=len(chunk);raw=buffer+chunk
                text=raw.decode("utf-8","ignore").lower()
                found=pl.Series([text]).str.extract_many(patterns,overlapping=True)[0].unique().to_list()
                for hit in found:
                    matches[hit].add(rel.as_posix())
                buffer=raw[-256:]
    return dict(scanned_by_suffix=dict(scanned),uncompressed_bytes=size,
                matches={k:dict(n_files=len(v),examples=sorted(v)[:4]) for k,v in sorted(matches.items())})

def main(verify):
    source={};checksums={};all_rows={}
    for month in MONTHS:
        rows,checksums[month]=month_data(month,["repo","base_commit","instance_id","problem_statement"])
        for row in rows:
            q=row["instance_id"];source[q]=month
            assert q not in all_rows or all_rows[q]==row
            all_rows[q]=row
    terms={r["repo"].lower() for r in all_rows.values()}
    terms|={s.replace("/","__") for s in terms}
    terms|={q.lower() for q in all_rows}
    overlaps=read(HERE/"exposure.json") if verify else exposure(terms)
    events={};reasons={};per_repo=Counter()
    for q in sorted(all_rows,key=lambda q:digest(q.encode())):
        row=all_rows[q];slug=row["repo"];issue=row["problem_statement"] or ""
        appearances=MENTION.findall(issue)
        previous=any(t in overlaps["matches"] for t in (slug.lower(),slug.lower().replace("/","__"),q.lower()))
        reason=("prior_repository_or_task" if previous else "restricted_topic" if BLOCK.search(q+" "+issue) else
                "no_written_py_file" if not appearances else "project_cap" if per_repo[slug]>=2 else "panel_cap" if len(events)>=60 else None)
        if reason:
            reasons[q]=reason
            continue
        per_repo[slug]+=1
        events[q]=dict(repo=slug,base=row["base_commit"],month=source[q],query_words=sorted(set(words(issue))),
                       mentions=list(dict.fromkeys(appearances)),issue_sha256=digest(issue.encode()))
    items={"cohort.json.gz":events,"roster.json":dict(month_sha256=checksums,loaded=len(all_rows),selected=len(events),
           repos=len(per_repo),reasons=dict(Counter(reasons.values())),excluded=reasons,
           pins={q:dict(repo=v["repo"],base=v["base"],month=v["month"]) for q,v in events.items()})}
    if not verify:
        items["exposure.json"]=overlaps
    for name,obj in items.items():
        p=HERE/name
        if verify:
            assert read(p)==obj
        else:
            write(p,obj)
    print("loaded",len(all_rows),"selected",len(events),len(per_repo),"repos",Counter(reasons.values()),flush=True)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
