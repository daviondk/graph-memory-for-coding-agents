"""Metadata-only selection of disjoint ordinary software-maintenance tasks from an existing public object manifest."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import polars as pl

HERE=Path(__file__).resolve().parent
OLD=HERE.parents[1]/"graph_memory_round72"
sys.path.insert(0,str(OLD/"native"))
from cohort import KNOWN,RELEASES,VER,UNSAFE
DATA=Path("D:/CodexResearch/x20-swe-context")
CAP=16
SAFE_DJANGO=re.compile(r"\b(?:orm|queryset|prefetch|aggregate|aggregation|migration|model field|template|formset|modeladmin)\b",re.I)
EXTRA=re.compile(r"\b(?:credential|csrf|xss|ssrf|rce|malicious|password|unsafe|auth(?:entication|orization)|permission escalation|sanitize|saniti[sz]ation)\b",re.I)
EXCLUDE=("native/cohort.json","native/alt-cohort.json","actions/roster.json.gz","registers/roster.json.gz","leader/roster.json.gz")


def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def store(p,v,verify=False):
    data=(json.dumps(v,sort_keys=True,indent=None if p.suffix==".gz" else 2)+"\n").encode()
    if verify:
        assert data==(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())
    else:
        p.write_bytes(gzip.compress(data,mtime=0) if p.suffix==".gz" else data)


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def select():
    old=set(KNOWN)
    for n in EXCLUDE:
        z=read(OLD/n)
        rows=z if isinstance(z,list) else z.get("roster",z.get("rows"))
        old.update(r["id"] for r in rows)
    refs=[DATA/n for n in ("SWEContextBench_Lite_Experience.parquet","SWEContextBench_Related_Lite.parquet")]
    for p in refs:
        old.update(pl.read_parquet(p,columns=["instance_id"]).get_column("instance_id").to_list())
    assert sha(VER)==read(OLD/"native/cohort.json")["metadata_sha256"]["verified"]
    table={task:(proj,text) for task,proj,text in pl.read_parquet(VER,columns=["instance_id","repo","problem_statement"]).iter_rows()}
    ground=OLD/"native/source-ledger.json.gz"
    pools={}
    for row in read(ground):
        sid=row.get("id")
        if row["release"]!=RELEASES[1] or sid not in table or sid in old or row["bytes"]>1500000:
            continue
        repo,text=table[sid]
        if not text.strip() or UNSAFE.search(text) or EXTRA.search(text):
            continue
        if repo=="django/django" and not SAFE_DJANGO.search(text):
            continue
        obj={k:row[k] for k in ("key","etag","bytes","id","release")}
        obj.update(repo=repo,question_sha256=sha256(text.encode()).hexdigest())
        pools.setdefault(repo,[]).append(obj)
    picks=[]
    for repo,group in sorted(pools.items()):
        group.sort(key=lambda r:sha256(("R73-reader-credit|"+r["key"]).encode()).hexdigest())
        picks.extend(group[:CAP])
    assert len({r["id"] for r in picks})==len(picks) and not old&{r["id"] for r in picks}
    evidence={str(p.name):sha(p) for p in [ground,VER,*refs]}
    evidence.update({n:sha(OLD/n) for n in EXCLUDE})
    return dict(rows=picks,roster_unique=len(picks),excluded_ids=len(old),eligible={k:len(v) for k,v in pools.items()},
                cap=CAP,selected=dict(Counter(r["repo"] for r in picks)),input_sha=evidence,
                verified_release=RELEASES[1],bound=sum(r["bytes"] for r in picks))


if __name__=="__main__":
    v=select()
    store(HERE/"roster.json.gz",v,"--verify" in sys.argv)
    print(v["roster_unique"],v["selected"],v["eligible"],v["bound"])
