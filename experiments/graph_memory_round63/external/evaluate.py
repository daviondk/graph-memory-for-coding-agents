"""Re-score the sealed permutations under the original ranks and token budgets."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import random
import re
from statistics import fmean
import tarfile
from prepare import BENCH, HERE, RETRIEVERS, author_rows, digest, read, write
from rank import ARMS

TOKEN_RE=re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[^A-Za-z0-9_\s]",re.UNICODE)
BUDGETS=(4000,8000)
NAMES=("Recall@1","Recall@5","Recall@10","Recall@20","Hit@5","MRR","BCY@4000","BCY@8000")
PUBLISHED={
    "lexical":[.4124,.5876,.2428,.3218,.4468],
    "repomap":[.3635,.6164,.2344,.2040,.3592],
    "bm25":[.2069,.4986,.1536,.1221,.2428]}


def labels(r):
    return dict(base=r["base_commit"],repo=r["repo"],paths=r["top_files"],gold=r["gold_files"],
                ranks=r["gold_ranks"],metrics={k:r["metrics"][k] for k in ("Recall@5","Recall@10","Recall@20","MRR")})


def measured_inputs(archive):
    details=author_rows(archive,labels)
    needed=defaultdict(set)
    for data in details.values():
        for r in data.values():
            needed[r["base"]].update(r["paths"])
    costs=defaultdict(dict)
    with tarfile.open(archive,"r|zst") as tar:
        for member in tar:
            if not member.name.startswith("./corpus/") or not member.name.endswith(".chunks.jsonl"):
                continue
            base=member.name.rsplit("/",1)[1].split(".")[0]
            if base not in needed:
                continue
            for line in tar.extractfile(member):
                r=json.loads(line)
                if r["kind"]=="file" and r["path"] in needed[base]:
                    txt=r.get("text") or ""
                    costs[base][r["path"]]=[len(TOKEN_RE.findall("### "+r["path"]+"\n")),
                                           len(TOKEN_RE.findall(txt)),int(bool(txt))]
    observations={}
    for m,rows in details.items():
        observations[m]={}
        for q,r in rows.items():
            pos={p:i for i,p in enumerate(r["paths"],1)}
            gold=r["gold"]
            assert len(gold)==len(set(gold))>0
            ranks=sorted(r["ranks"][p] for p in gold if r["ranks"].get(p) is not None)
            assert all(i>=1 for i in ranks)
            assert sorted(pos[p] for p in gold if p in pos)==[i for i in ranks if i<=20]
            observations[m][q]=dict(repo=r["repo"],base=r["base"],n_gold=len(gold),ranks=ranks,
                costs=[costs[r["base"]].get(p) for p in r["paths"]],official=r["metrics"])
    return observations


def evaluate(permutation,r):
    assert sorted(permutation)==list(range(1,21))
    positives=set(r["ranks"])
    eligible=[new for new,old in enumerate(permutation,1) if old in positives]
    later=[i for i in r["ranks"] if i>20]
    ranks=eligible+later
    n=r["n_gold"]
    scores={f"Recall@{k}":sum(i<=k for i in eligible)/n for k in (1,5,10,20)}
    scores["Hit@5"]=int(any(i<=5 for i in eligible))
    scores["MRR"]=1/min(ranks) if ranks else 0
    for budget in BUDGETS:
        left=budget
        covered=0
        for slot in permutation:
            item=r["costs"][slot-1]
            if item is None:
                continue
            header,body,separator=item
            if left>header and body>0 and slot in positives:
                covered+=1
            left-=header+body+separator
            if left<=0:
                break
        scores[f"BCY@{budget}"]=covered/n
    return scores


def contrast(rows, source, comparator):
    grouped=defaultdict(list)
    for row in rows.values():
        s=row["scores"][source]
        grouped[row["repo"]].append(s["size"]["Recall@5"]-s[comparator]["Recall@5"])
    deltas=[x for ds in grouped.values() for x in ds]
    rng=random.Random(63035)
    groups=sorted(grouped)
    distribution=[]
    for _ in range(10000):
        drawn=rng.choices(groups,k=len(groups))
        distribution.append(fmean(x for repo in drawn for x in grouped[repo]))
    distribution.sort()
    return dict(delta=fmean(deltas),wins=sum(x>0 for x in deltas),losses=sum(x<0 for x in deltas),
                ties=deltas.count(0),repo_mean=fmean(map(fmean,grouped.values())),
                ci=[distribution[249],distribution[9749]],
                projects={repo:dict(n=len(ds),delta=fmean(ds)) for repo,ds in grouped.items()})


def analyze(observations):
    assert all(digest(HERE/name)==value for name,value in read(HERE/"seal.json").items())
    assert digest(HERE/"PACKING_PROTOCOL_RU.md")=="b1f7257fc9d502afb12508a7112b9ff111fb0a74ff15a94ff89ebf043b99dfd4"
    inputs=read(HERE/"inputs.json.gz")["tasks"]
    ranks=read(HERE/"ranked-indices.json.gz")
    rows={}
    for q,r in inputs.items():
        row=dict(repo=r["repo"],active="disabled" not in r,n_events=len(r.get("events",[])),scores={},changes={})
        for method in RETRIEVERS:
            official=observations[method][q]
            assert (official["repo"],official["base"])==(r["repo"],r["base"])
            scored={arm:evaluate(order,official) for arm,order in ranks[q][method].items()}
            assert all(abs(scored["base"][k]-v)<1e-12 for k,v in official["official"].items())
            row["scores"][method]=scored
            row["changes"][method]={}
            for control in ("base","count","shift"):
                a,b=(ranks[q][method][m] for m in ("size",control))
                row["changes"][method][control]=[int(a!=b),int(a[:5]!=b[:5]),int(set(a[:5])!=set(b[:5]))]
        rows[q]=row
    output={}
    for panel,selected in (("all58",rows),("history54",{q:v for q,v in rows.items() if v["active"]})):
        out={}
        for m in RETRIEVERS:
            means={a:{k:fmean(r["scores"][m][a][k] for r in selected.values()) for k in NAMES} for a in ARMS}
            controls={a:contrast(selected,m,a) for a in ("base","count","shift")}
            changes={a:list(map(sum,zip(*(r["changes"][m][a] for r in selected.values())))) for a in controls}
            out[m]=dict(means=means,contrasts=controls,changed=changes)
        output[panel]=dict(n=len(selected),repos=len(set(r["repo"] for r in selected.values())),
                           nonempty=sum(r["n_events"]>0 for r in selected.values()),sources=out)
    for m,values in PUBLISHED.items():
        actual=output["all58"]["sources"][m]["means"]["base"]
        ordered=[actual[k] for k in ("Recall@5","Recall@20","MRR","BCY@4000","BCY@8000")]
        assert all(abs(x-y)<=.00005001 for x,y in zip(ordered,values)),(m,ordered,values)
    return rows,output


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--archive",type=Path,default=BENCH)
    p.add_argument("--verify",action="store_true")
    p.add_argument("--rehydrate",action="store_true",help="Re-extract positions and canonical token costs from the actual archive.")
    args=p.parse_args()
    file=HERE/"evaluation-inputs.json.gz"
    if args.rehydrate or not args.verify:
        data=measured_inputs(args.archive)
        if args.verify:
            assert read(file)==data
        else:
            write(file,data)
    rows,results=analyze(read(file))
    for path,obj in (("per-query.json.gz",rows),("results.json",results)):
        if args.verify:
            assert obj==read(HERE/path)
        else:
            write(HERE/path,obj)
    print("All 58 tasks; all 3 reference rows verified against Table 25.")
