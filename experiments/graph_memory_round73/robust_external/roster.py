"""Metadata-only dual-source issue holdout, stratified using no trajectory content."""
import csv
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
import sys
import re
HERE=Path(__file__).resolve().parent
R73=HERE.parent
sys.path.insert(0,str(R73/"online"))
from select_data import DATA,EXCLUDE,EXTRA,KNOWN,OLD,RELEASES,SAFE_DJANGO,UNSAFE,VER,read,sha,store
import polars as pl
EXP=OLD.parent
CODE="verified/20241221_codestory_midwit_claude-3-5-sonnet_swe-search"
MAPPER=Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context/evaluation_library.csv")
SOURCE3=Path("D:/CodexResearch/x20-bench-workspace/work/graph_memory_round3/real_swe/selection.json")
ALLOWED={"django/django","astropy/astropy","sympy/sympy","matplotlib/matplotlib","scikit-learn/scikit-learn","sphinx-doc/sphinx","pydata/xarray","pytest-dev/pytest","pylint-dev/pylint","mwaskom/seaborn"}
EXTRA2=re.compile(r"\b(?:vuln\w*|pentest|penetration test|phishing|malware|payload|shellcode|remote code execution|sandbox escape|brute[- ]force|cryptograph\w*|sql injection|buffer overflow|credential\w*)\b",re.I)

def exclusions():
    excluded=set(KNOWN);counts={"KNOWN":len(KNOWN)};hashes={}
    def add(f,ids):
        group=set(ids);excluded.update(group);counts[f.name+"|"+f.parent.name]=len(group);hashes[f.parent.name+"/"+f.name]=sha(f)
    for f in [*(OLD/n for n in EXCLUDE),R73/"online/roster.json.gz"]:
        v=read(f);rows=v if isinstance(v,list) else v.get("rows",v.get("roster"))
        add(f,[r["id"] for r in rows])
    for n in ("SWEContextBench_Lite_Experience.parquet","SWEContextBench_Related_Lite.parquet"):
        f=DATA/n;add(f,pl.read_parquet(f,columns=["instance_id"]).get_column("instance_id").to_list())
    for name in ("graph_memory_round16/anchor_transfer","graph_memory_round61/search_transfer","graph_memory_round65/transfer","graph_memory_round67/unseen"):
        f=EXP/name/"cohort.json";add(f,read(f)["tasks"])
    if MAPPER.is_file():add(MAPPER,[r["instance_id"] for r in csv.DictReader(MAPPER.read_text("utf-8-sig").splitlines())])
    if SOURCE3.is_file():add(SOURCE3,[r["instance_id"] for r in read(SOURCE3)])
    return excluded,counts,hashes

def select():
    old,counts,hashes=exclusions();tables={}
    assert sha(VER)==read(OLD/"native/cohort.json")["metadata_sha256"]["verified"]
    official={i:(r,t) for i,r,t in pl.read_parquet(VER,columns=["instance_id","repo","problem_statement"]).iter_rows()}
    rejected={};sizes={};ranks={}
    for panel,ledger,release in (("moatless","source-ledger.json.gz",RELEASES[1]),("codestory","alt-ledger.json.gz",CODE)):
        f=OLD/"native"/ledger;hashes[f.name]=sha(f);pool=defaultdict(list);why=Counter()
        for row in read(f):
            if row["release"]!=release:continue
            i=row.get("id")
            if i not in official:why["no_official_id"]+=1;continue
            if i in old:why["prior_issue"]+=1;continue
            if row["bytes"]>3_000_000:why["byte_cap"]+=1;continue
            proj,statement=official[i]
            if proj not in ALLOWED:why["project_scope"]+=1;continue
            if (not statement.strip() or UNSAFE.search(statement) or EXTRA.search(statement) or EXTRA2.search(statement)
                or (proj=="django/django" and not SAFE_DJANGO.search(statement))):why["topic"]+=1;continue
            obj={k:row[k] for k in ("key","etag","bytes","id","release")}
            obj.update(repo=proj,statement_sha=sha256(statement.encode()).hexdigest());pool[proj].append(obj)
        for group in pool.values():group.sort(key=lambda r:sha256(("R73/external/robust/"+r["key"]).encode()).hexdigest())
        ranks[panel]=[group[j] for j in range(max(map(len,pool.values()),default=0)) for proj,group in sorted(pool.items()) if j<len(group)]
        sizes[panel]={p:len(g) for p,g in sorted(pool.items())};rejected[panel]=why
    chosen={"moatless":[],"codestory":[]};taken=set()
    for _ in range(30):
        for panel in chosen:
            row=next((r for r in ranks[panel] if r["id"] not in taken),None)
            if row:chosen[panel].append(row);taken.add(row["id"])
    assert taken.isdisjoint(old)
    assert len(taken)==sum(map(len,chosen.values()))
    disjoint={p:[r["id"] for r in vals] for p,vals in chosen.items()}
    # Fill remaining slots with fresh cross-agent replications; flag the disjoint sensitivity.
    for panel,group in chosen.items():
        ids={r["id"] for r in group}
        group.extend([r for r in ranks[panel] if r["id"] not in ids][:30-len(group)])
        assert len({r["id"] for r in group})==len(group)
    return dict(rows=chosen,eligible=sizes,rejected=rejected,excluded_union=len(old),exclusion_counts=counts,
        disjoint=disjoint,excluded_files=hashes,verified_sha=sha(VER),selected_by_repo={p:dict(Counter(r["repo"] for r in vs)) for p,vs in chosen.items()})

if __name__=="__main__":
    v=select();store(HERE/"roster.json.gz",v,"--verify" in sys.argv)
    print(v["excluded_union"],v["selected_by_repo"],v["eligible"],v["rejected"],sum(r["bytes"] for v in v["rows"].values() for r in v))
