"""Fetch gold-only columns after rank publication; independently validate file headers with Git."""
import argparse
import ast
from collections import Counter,defaultdict
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import random
import re
from statistics import mean
import subprocess
import urllib.request
import polars as pl
import sys
import numpy as np
from cohort import HERE,MONTHS,REV as PYREV,read,write
sys.path.insert(0,str(HERE/"multi"))
from select_tasks import EXT,REV as MULTIREV

PROPOSED="locked_history"
def clean_header(s):
    s=s.strip()
    if s.startswith('"') and s.endswith('"'):
        value=ast.literal_eval(s)
        try:
            return value.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError,UnicodeDecodeError):
            return value
    return s

def file_labels(patch):
    paths=set()
    for block in re.split(r"(?m)^diff --git ",patch)[1:]:
        first,*lines=block.splitlines()
        fallback=re.match(r'(?:a/.*?|"a/.*?") (b/.*|"b/.*")$',first)
        new,old=None,None
        for line in lines:
            if line.startswith("@@") or line.startswith("GIT binary patch"):
                break
            if line.startswith("--- "):
                old=clean_header(line[4:].split("\t",1)[0])
            if line.startswith("+++ "):
                new=clean_header(line[4:].split("\t",1)[0])
            if line.startswith("rename to "):
                new="b/"+clean_header(line[len("rename to "):])
        dest=old if new=="/dev/null" else new
        if not dest and fallback:
            dest=clean_header(fallback.group(1))
        assert dest and dest[:2] in ("a/","b/"),first
        paths.add(dest[2:])
    return sorted(paths)

def read_labels(root,pins,is_multi):
    meta=read(root/"roster.json")
    expected=meta["source_sha256" if is_multi else "month_sha256"]
    revision,dataset=(MULTIREV,'MultiLang') if is_multi else (PYREV,'SWE-bench-Live')
    result={};git_check=Counter()
    for partition in (EXT if is_multi else MONTHS):
        allowed={q for q,task in pins.items() if task["language" if is_multi else "month"]==partition}
        if not allowed:
            continue
        url=f"https://huggingface.co/datasets/SWE-bench-Live/{dataset}/resolve/{revision}/data/{partition}-00000-of-00001.parquet"
        with urllib.request.urlopen(url,timeout=150) as r:
            payload=r.read(98_000_001)
        assert len(payload)<=98_000_000 and sha256(payload).hexdigest()==expected[partition]
        rows=(pl.scan_parquet(BytesIO(payload)).filter(pl.col("instance_id").is_in(sorted(allowed)))
              .select(["instance_id","patch"]).collect().to_dicts())
        del payload
        for r in rows:
            q=r["instance_id"]
            if q not in allowed:
                continue
            patch=r["patch"] or ""
            labels=file_labels(patch)
            # Pure numstat is independently parsed by Git. No file is ever applied to a working tree.
            proc=subprocess.run(["git","apply","--numstat","-z","--allow-empty"],input=patch.encode(),
                                 cwd=Path("D:/"),capture_output=True,timeout=25)
            assert proc.returncode==0,(q,proc.stderr.decode()[:200])
            entries=[x.split(b"\t",2)[2].decode("utf-8","surrogateescape") for x in proc.stdout.split(b"\0") if x]
            assert set(entries)==set(labels),(q,entries,labels)
            git_check["labels"]+=len(labels);git_check["patches"]+=1
            result[q]=dict(gold=labels,patch_sha256=sha256(patch.encode()).hexdigest())
    assert set(result)==set(pins)
    return dict(rows=result,git_numstat=dict(git_check))

def metrics(ranking,gold):
    places=[i for i,p in enumerate(ranking,1) if p in gold]
    return {**{"Recall@"+str(k):sum(i<=k for i in places)/len(gold) for k in (5,10,20)},
            "Hit@5":int(bool(places and places[0]<=5)),"MRR@20":1/places[0] if places else 0}

@lru_cache(maxsize=32)
def draws_for(n):
    rng=random.Random(690517)
    return np.array([rng.choices(range(n),k=n) for _ in range(10000)])

def paired(rows,left,right,k):
    groups=defaultdict(list)
    for r in rows.values():
        groups[r["repo"]].append(r["scores"][left][k]-r["scores"][right][k])
    gs=[groups[r] for r in sorted(groups)];n=len(gs)
    if not n:
        return None
    sizes=np.array(list(map(len,gs)));sums=np.array(list(map(sum,gs)))
    draws=draws_for(n)
    ci=np.sort(sums[draws].sum(axis=1)/sizes[draws].sum(axis=1))[[249,9749]].tolist()
    repo_ci=np.sort((sums/sizes)[draws].mean(axis=1))[[249,9749]].tolist()
    d=[x for g in gs for x in g]
    return dict(delta=mean(d),ci95=ci,repo_delta=mean(map(mean,gs)),repo_ci95=repo_ci,
                wins=sum(v>1e-12 for v in d),losses=sum(v< -1e-12 for v in d),ties=sum(abs(v)<=1e-12 for v in d))

def summary(rows):
    if not rows:
        return dict(n=0)
    example=next(iter(rows.values()))["scores"]
    scores={m:{k:mean(r["scores"][m][k] for r in rows.values()) for k in example[m]} for m in example}
    return dict(n=len(rows),repos=len({r["repo"] for r in rows.values()}),mean=scores,
                contrasts={m:{k:paired(rows,PROPOSED,m,k) for k in ("Recall@5","Recall@10")} for m in example if m!=PROPOSED})

def evaluate(root,gold):
    rank=read(root/"ranks.json.gz");obj=read(root/"snapshots.json.gz");tasks=read(root/"cohort.json.gz")
    rows={};notes=Counter();mode=Counter();raw={};langs=Counter()
    for q,r in rank.items():
        labels=set(gold["rows"][q]["gold"]);catalog=set(obj[q]["catalog"]);paths=r["paths"];a=r["anchor"]
        refs=set(paths);notes["roster"]+=1;mode[r["mode"]]+=1;langs[tasks[q].get("language","python")]+=1
        notes["resolved_anchor"]+=a is not None;notes["anchor_gold"]+=a in labels;notes["anchor_in_top20"]+=a in refs
        notes["any_anchor_history"]+=bool(r["events"]);notes["positive_historical_neighbour_in_pool"]+=any(e[2] for e in r["events"])
        notes["all_gold"]+=len(labels);notes["gold_in_pool"]+=len(refs&labels)
        notes["gold_outside_confirmed_base"]+=len(labels-catalog) if r["mode"]!="no_catalog" else 0
        notes["subjects_with_gold_in_pool"]+=bool(refs&labels)
        if not labels:
            notes["empty_gold"]+=1
            continue
        def score(goal):
            return {m:metrics([paths[i] for i in order],goal) for m,order in r["orders"].items()}
        all_scores=score(labels)
        assert all_scores[PROPOSED]["Recall@5"]==all_scores["path_history"]["Recall@5"]
        assert len({v["Recall@20"] for v in all_scores.values()})==1
        rows[q]=dict(repo=r["repo"],scores=all_scores)
        remainder=labels-{a}
        raw[q]=dict(**rows[q],outside_anchor=score(remainder) if remainder else None,mode=r["mode"],anchor=bool(a),anchor_is_gold=a in labels,
                     positive_edges=any(e[2] for e in r["events"]),labels=len(labels),in_pool=len(labels&refs),language=tasks[q].get("language","python"))
    other={q:dict(repo=v["repo"],scores=v["outside_anchor"]) for q,v in raw.items() if v["outside_anchor"] is not None}
    return raw,dict(all=summary(rows),other_gold=summary(other),observed_nontarget_anchor=summary({q:rows[q] for q,v in raw.items() if v["anchor"] and not v["anchor_is_gold"]}),unresolved_anchor=summary({q:rows[q] for q,v in raw.items() if not v["anchor"]}),resolved=summary({q:rows[q] for q,v in raw.items() if v["anchor"]}),
                    positive_edges=summary({q:rows[q] for q,v in raw.items() if v["positive_edges"]}),
                    available=summary({q:rows[q] for q,v in raw.items() if v["mode"]!="no_catalog"}),coverage=dict(notes),modes=dict(mode),languages=dict(langs))

def main(verify):
    for root in (HERE,HERE/"multi"):
        p=root/"labels.json.gz";roster=read(root/"roster.json")["pins"]
        seal=read(root/"seal.json")
        assert sha256((root/"ranks.json.gz").read_bytes()).hexdigest()==seal["ranks.json.gz"]
        if verify or p.exists():
            gold=read(p)
        else:
            gold=read_labels(root,roster,root!=HERE);write(p,gold)
        rows,res=evaluate(root,gold)
        for file,obj in (("per-issue.json.gz",rows),("results.json",res)):
            if verify:
                assert read(root/file)==obj
            else:
                write(root/file,obj)
        print(root.name,res["coverage"],res["all"]["contrasts"]["path_history"]["Recall@10"],flush=True)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
