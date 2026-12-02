"""Reproduce the official k=2 session score and the predeclared exact PR-number endpoint."""
import argparse
import json
from random import Random
import re
from statistics import mean
import subprocess
from predict_budget import ARMS, parent_read, read, save, verify
from source import BASE, DATA, hashes, retrieve

PR_RE=re.compile(r"(?:#|\bPR\s*#?\s*)(\d+)\b",re.I)
SCORE_JS="""
import {readFileSync} from 'node:fs';
import {stripTypeScriptTypes} from 'node:module';
const x=JSON.parse(readFileSync(0,'utf8'));
const src=stripTypeScriptTypes(x.module);
const {scoreQuestion}=await import('data:text/javascript;base64,'+Buffer.from(src).toString('base64'));
const answer=x.rows.map(([q,seq,k,arm])=>{
    const r=scoreQuestion(q,seq.map(sessionId=>({sessionId})),k,arm,0);
    return [r.hit,r.recallAtK,r.precisionAtK,r.recallAllAtK];
});
console.log(JSON.stringify(answer));
"""

def project():
    name=DATA+"queries.json"
    b=retrieve(BASE+name,8000)
    assert hashes(b)==parent_read("sources.json")["files"][name]
    allowed={q["id"] for q in parent_read("inputs.json.gz")["questions"] if q["question"].lower().startswith("which pr ")}
    return {q["id"]:dict(answer=q["answer"],numbers=sorted({int(n) for n in PR_RE.findall(q["answer"])}))
            for q in json.loads(b) if q["id"] in allowed}

def contrast(ds):
    rng=Random(820423)
    bs=sorted(sum(rng.choices(ds,k=len(ds)))/len(ds) for _ in range(10000))
    return dict(delta=mean(ds),ci=[bs[249],bs[9749]],wins=sum(x>0 for x in ds),losses=sum(x<0 for x in ds),ties=ds.count(0))

def evaluate(ranked,labels,pr):
    original=[]
    native_input=[]
    tasks={}
    for q,arms in sorted(ranked.items()):
        gold=set(labels[q]["goldSessionIds"])
        ref=pr.get(q,{}).get("numbers",[])
        found={}
        for arm,r in arms.items():
            yes=len(set(r["slate"])&gold)
            choices=[int(x in gold) for x in r["choices"]]
            nums=[int(x==ref[0]) for x in r["pr"]] if len(ref)==1 else []
            found[arm]=dict(hit2=int(bool(yes)),all2=int(yes==len(gold)),recall2=yes/len(gold),precision2=yes/2,
                            hit1=mean(choices),by_orientation=choices,pr=nums,pr_answers=r["pr"],slate=r["slate"])
            for seq,k in [(r["slate"],2)]+[([s] if s else [],1) for s in r["choices"]]:
                n=len(set(seq)&gold)
                original.append([bool(n),n/len(gold),n/k,int(n==len(gold))])
                native_input.append([dict(id=q,type=labels[q]["type"],goldSessionIds=sorted(gold)),seq,k,arm])
        assert len({r["slate"][0] for r in arms.values()})==1
        tasks[q]=dict(gold=sorted(gold),anchor=arms["BM25"]["slate"][0],anchor_hit=arms["BM25"]["slate"][0] in gold,
                      arms=found,eligible_pr=len(ref)==1)
    obj=dict(module=parent_read("upstream.json.gz")["eval/runner/score.ts"],rows=native_input)
    result=subprocess.run(["node","--disable-warning=ExperimentalWarning","--input-type=module","-e",SCORE_JS],
                          input=json.dumps(obj).encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True)
    assert original==json.loads(result.stdout)
    panels={}
    for label,group in (("all",list(tasks.values())),("multi",[r for r in tasks.values() if len(r["gold"])>1]),
                        ("single",[r for r in tasks.values() if len(r["gold"])==1])):
        metrics={}
        for arm in ARMS:
            data=[r["arms"][arm] for r in group]
            metrics[arm]={k:mean(r[k] for r in data) for k in ("hit2","recall2","precision2","all2","hit1")}
            eligible=[r["pr"] for r in data if r["pr"]]
            metrics[arm].update(pr_questions=len(eligible),pr_success=sum(map(sum,eligible)),pr_responses=2*len(eligible))
        pairs={}
        for control in ("BM25","Shuffled"):
            for k in ("all2","recall2","hit2","hit1"):
                differences=[r["arms"]["Link"][k]-r["arms"][control][k] for r in group]
                pairs[f"Link-{control}/{k}"]=contrast(differences)
        panels[label]=dict(n=len(group),arms=metrics,contrasts=pairs)
    calls=read("calls.json.gz")
    activity={}
    for m in ARMS:
        rows=[r for k,r in calls.items() if k.endswith("/"+m)]
        activity[m]=dict(scored=len(rows),errors=sum(len(r["errors"]) for r in rows),
                         missing=sum(r["model_input"] is None for r in rows),
                         same_slate_as_bm25=sum(t["arms"][m]["slate"]==t["arms"]["BM25"]["slate"] for t in tasks.values()),
                         model_input=sum(r["model_input"] or 0 for r in rows),model_output=sum(r["output_tokens"] for r in rows),
                         unpadded_mean=mean(r["meaningful_tokens"] for r in rows),elapsed_s=round(sum(r["seconds"] for r in rows),6))
    return tasks,dict(panels=panels,activity=activity,native_score_rows=len(original),pr_candidates=len(pr))

def run(check=False,upstream=False):
    verify()
    if not check or upstream:
        save("pr-labels.json",project(),check)
    scores,result=evaluate(read("predictions.json.gz"),parent_read("labels.json.gz"),read("pr-labels.json"))
    save("scores.json.gz",scores,check)
    save("results.json",result,check)
    print(result["panels"]["all"]["contrasts"]["Link-BM25/all2"])
    print(result["panels"]["all"]["arms"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--upstream",action="store_true")
    a=cli.parse_args()
    run(a.verify,a.upstream)
