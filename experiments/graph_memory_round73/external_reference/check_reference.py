"""Reproduce the published Vibe seed totals and inspect the released Lite oracle IDs."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
from hashlib import sha256
import json
from math import comb
import os
from pathlib import Path

import polars as pl

HERE = Path(__file__).resolve().parent
R72 = HERE.parents[1] / "graph_memory_round72"
SWE_DATA = Path(os.environ.get("SWE_CONTEXT_DATA", "D:/CodexResearch/x20-swe-context"))
original_library = Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context/evaluation_library.csv")
LIBRARY = Path(os.environ.get("SWE_TRACE_LIBRARY", original_library if original_library.exists() else HERE / "evaluation_library.csv"))
VIBE = Path(os.environ.get("VIBE_TARGET_TABLE", "D:/CodexResearch/x20-official-vibe/VibeMemBench/benchmark/test.parquet"))
SWE_REV = "12c65bd15e2559bc808065565e941ee7bbbd008f"
VIBE_REV = "11164976b4f920cdb0d0cd570ca572e49acea1e8"
PAPER = "https://arxiv.org/html/2609.23570v1"
BUCKETS = HERE / "published-buckets.json"
REM = "https://arxiv.org/html/2610.27377v1"
REPLICATES = HERE / "published-replicates.json"
GEMMA_REV = "2eea9c6678a63ebe94850326d21ab722a868bdce"
GEMMA_SOURCE = f"https://raw.githubusercontent.com/renorai/gemma4-memory-study/{GEMMA_REV}/results/run_rows.jsonl"
GEMMA_PAIRS = HERE / "published-task-pairs.json"
EXPECTED_PARQUET = {
    "SWEContextBench_Lite_Experience.parquet": "7a21f37b8bc179c7db5beeb14e88ac538ba283455c776e6b2535bbfb6e3551b4",
    "SWEContextBench_Related_Lite.parquet": "1930b392f7beb17a0d87c2e79d1eb889af2c5996b23a003386651ba64a68b8f3",
    "SWEContextBench_Relationship.parquet": "f59b1a0fd021c6608bd185f15113cbbd26f804c20494da6d4827adb9ea70edb5",
}


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def read(root,filename):
    return json.loads(gzip.decompress((root/filename).read_bytes()))


def retrieve_buckets():
    import requests
    from bs4 import BeautifulSoup
    document=requests.get(PAPER,timeout=30)
    document.raise_for_status()
    item=BeautifulSoup(document.content,"html.parser").find(id="A18.T23")
    rows=[]
    for tr in item.select("tr"):
        cells=tr.find_all(["td","th"],recursive=False)
        if not cells or "/4" not in cells[0].get_text():continue
        def number(cell):
            math=cell.find("math")
            text=math.get("alttext") if math is not None else cell.get_text(strip=True)
            return int(text.replace("\N{MINUS SIGN}","-").strip("+"))
        rows.append([int(cells[0].get_text(strip=True).split("/")[0]),*(number(c) for c in cells[1:])])
    assert len(rows)==5
    return dict(source=PAPER+"#A18.T23",columns=["base_resolved_seeds","targets","up","down","won","lost"],rows=rows)


def check_swe():
    exp,targets,rel=[SWE_DATA/("SWEContextBench_"+k+".parquet") for k in ("Lite_Experience","Related_Lite","Relationship")]
    assert {p.name:digest(p) for p in (exp,targets,rel)} == EXPECTED_PARQUET
    pool=set(pl.read_parquet(exp,columns=["instance_id"])["instance_id"])
    question=set(pl.read_parquet(targets,columns=["instance_id"])["instance_id"])
    gold=defaultdict(list)
    for q,r in pl.read_parquet(rel,columns=["related_instance_id","experience_instance_id"]).iter_rows():
        if q in question:gold[q].append(r)
    assert question==gold.keys()
    with LIBRARY.open(encoding="utf-8-sig") as src:
        alias={r["instance_id"]:sha256(("r72-source/"+r["trace_key"]).encode()).hexdigest()[:20] for r in csv.DictReader(src)}
    assert alias.keys()==pool
    earlier=read(R72/"reader","per-target.json.gz")
    assert set(earlier)==question
    rules={"first":lambda xs:{xs[0]}, "last":lambda xs:{xs[-1]}, "any":set}
    out={}
    for rule,fn in rules.items():
        scores=Counter()
        absent=[]
        for q,refs in gold.items():
            relevant=fn(refs)&pool
            if not relevant:
                absent.append(q)
            ids={alias[r] for r in relevant}
            for k,chosen in earlier[q]["arms"].items():
                scores[k]+=chosen["chosen"] in ids
        out[rule]=dict(targets_with_available_label=len(question)-len(absent),missing=sorted(absent),top1=scores)
    hashes={p.name:digest(p) for p in (exp,targets,rel,R72/"reader/per-target.json.gz")}
    hashes["evaluation_library.csv"]=digest(LIBRARY)
    return dict(revision=SWE_REV,n=len(question),pool=len(pool),multilink=sum(len(set(x))>1 for x in gold.values()),
                cases_with_missing_candidate={q:refs for q,refs in gold.items() if not set(refs)<=pool},
                rules=out,sha256=hashes)


def retrieve_replicates():
    import requests
    from bs4 import BeautifulSoup
    response=requests.get(REM,timeout=30)
    response.raise_for_status()
    table=BeautifulSoup(response.content,"html.parser").find(id="A3.T4")
    rows={}
    for row in table.select("tr"):
        cells=[c.get_text(" ",strip=True) for c in row.find_all(["td","th"],recursive=False)]
        if cells and cells[0] in ("No memory","REM"):
            rows[cells[0]]=[int(x) for x in cells[1].split(",")]
    assert set(rows)=={"No memory","REM"} and all(len(x)==3 for x in rows.values())
    return dict(source=REM+"#A3.T4",per_replicate=rows,denominator=99)


def check_rem():
    released=json.loads(REPLICATES.read_text())
    counts={k:sum(v) for k,v in released["per_replicate"].items()}
    total=3*released["denominator"]
    # Paired discordances are reported separately by the authors in Section 5.1.
    wins,losses=20,12
    assert counts["REM"]-counts["No memory"]==wins-losses
    both=wins+losses
    exact_p=2*sum(comb(both,i) for i in range(losses+1))/2**both
    assert round(exact_p,2)==0.22
    return dict(resolved=counts,total=total,paired_discordances=[wins,losses],mcnemar_exact_p=exact_p,table=released["source"])


def retrieve_gemma_pairs():
    import requests
    response=requests.get(GEMMA_SOURCE,timeout=30)
    response.raise_for_status()
    rows=[json.loads(line) for line in response.content.splitlines()]
    pairs=defaultdict(dict)
    for row in rows:
        if row["run"]!=1 or row.get("exploratory_partial") or row.get("phase")=="R":
            continue
        key=(row["backend"], row["task_id"])
        assert row["arm"] not in pairs[key]
        pairs[key][row["arm"]]=row["success"]
    assert all(v.keys()=={"none","recap"} for v in pairs.values())
    return dict(source=GEMMA_SOURCE,sha256=sha256(response.content).hexdigest(),source_rows=len(rows),
                columns=["backend","task_id","none","recap"],
                paired_run1=[[b,t,v["none"],v["recap"]] for (b,t),v in sorted(pairs.items())])


def check_gemma():
    obj=json.loads(GEMMA_PAIRS.read_text())
    rows=obj["paired_run1"]
    assert len({r[1] for r in rows})==len(rows)==98
    groups={"initial":[r for r in rows if r[0]!="aws-l40s"],
            "extension":[r for r in rows if r[0]=="aws-l40s"],"all":rows}
    out={}
    for label,group in groups.items():
        wins=sum(c<m for _,_,c,m in group)
        losses=sum(c>m for _,_,c,m in group)
        discordant=wins+losses
        p=min(1.,2*sum(comb(discordant,k) for k in range(min(wins,losses)+1))/2**discordant)
        out[label]=dict(n=len(group),none=sum(r[2] for r in group),recap=sum(r[3] for r in group),
                        wins=wins,losses=losses,exact_p=p)
    assert [(out[s]["recap"],out[s]["none"]) for s in groups]==[(29,25),(18,23),(47,48)]
    return dict(revision=GEMMA_REV,sha256=obj["sha256"],source_rows=obj["source_rows"],panels=out)


def check_vibe():
    assert digest(VIBE) == "22238743ca143276e3ff4616f569b3921c42945bfee1a6aa8fa376a02feebb98"
    table=json.loads(BUCKETS.read_text())
    rows=table["rows"]
    assert sorted(r[0] for r in rows)==list(range(5))
    n=sum(r[1] for r in rows); control=sum(r[0]*r[1] for r in rows)
    won=sum(r[4] for r in rows); lost=-sum(r[5] for r in rows)
    uplift=sum(r[2] for r in rows); down=sum(r[3] for r in rows)
    memory=control+won-lost
    tasks=pl.read_parquet(VIBE,columns=["repo","instance_id","language"])
    assert tasks["instance_id"].n_unique()==tasks.height==n==111
    assert (round(100*control/(4*n),1),round(100*memory/(4*n),1))==(55.0,57.0)
    return dict(model="glm-5",method="MemoryOS",targets=n,repos=tasks["repo"].n_unique(),seeds=4*n,
                baseline_resolved=control,memory_resolved=memory,net_seeds=won-lost,
                improved_targets=uplift,regressed_targets=down,unchanged_targets=n-uplift-down,
                gained_seeds_on_improved_targets=won,lost_seeds_on_regressed_targets=lost,
                delta_pp=100*(memory-control)/(4*n),table=table["source"],buckets_sha256=digest(BUCKETS),
                data_revision=VIBE_REV,target_table_sha256=digest(VIBE))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--refetch",action="store_true")
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if args.refetch:
        for path,fetch in ((BUCKETS,retrieve_buckets),(REPLICATES,retrieve_replicates),(GEMMA_PAIRS,retrieve_gemma_pairs)):
            obj=fetch()
            if args.verify:
                assert obj==json.loads(path.read_text())
            else:
                path.write_bytes((json.dumps(obj,indent=2)+"\n").encode())
    result=dict(swe=check_swe(),vibe=check_vibe(),rem=check_rem(),gemma=check_gemma())
    saved=HERE/"receipt.json"
    if args.verify:
        assert json.loads(saved.read_text())==result
    else:
        saved.write_bytes((json.dumps(result,sort_keys=True,indent=2)+"\n").encode())
    print(json.dumps(result,sort_keys=True))
