"""After answer publication, score chosen paths against official changes and compare paired task outcomes."""
import json
import random
from collections import Counter
from math import comb
from statistics import mean
from prepare import ARMS,HERE,PRIOR,load,previous

SEED=660329
PAIRS=(("real","permuted"),("real","masked"),("real","plain"),("masked","plain"))


def effect(rows,a,b):
    if not rows:
        return None
    d={r["q"]:r["hit"][a]-r["hit"][b] for r in rows}
    by={}
    for r in rows:
        by.setdefault(r["project"],[]).append(d[r["q"]])
    projects=sorted(by); sizes={p:len(by[p]) for p in projects}; sums={p:sum(by[p]) for p in projects}
    gen=random.Random(SEED)
    values=[]
    for _ in range(10000):
        selection=gen.choices(projects,k=len(projects))
        values.append(sum(sums[g] for g in selection)/sum(sizes[g] for g in selection))
    values.sort()
    def percentile(q):
        x=(len(values)-1)*q;i=int(x)
        return values[i]+(x-i)*(values[min(i+1,len(values)-1)]-values[i])
    wins=sum(v>0 for v in d.values());losses=sum(v<0 for v in d.values());n=wins+losses
    p=min(1.,2*sum(comb(n,k) for k in range(min(wins,losses)+1))/2**n) if n else 1.
    return dict(delta_task=mean(d.values()),delta_equal_repo=mean(sums[g]/sizes[g] for g in projects),ci95=[percentile(.025),percentile(.975)],wins=wins,
                losses=losses,ties=len(rows)-n,sign_exact_p=p,changed_path=sum(r["selected"][a]!=r["selected"][b] for r in rows),
                delta_by_repo={g:sums[g]/sizes[g] for g in projects})


def main():
    seal=load(HERE/"seal.json")
    for n,f in (("packs","packs.json"),("answers","answers.jsonl"),("hardware","hardware.json")):
        assert previous.digest((HERE/f).read_bytes())==seal[n]
    old=load(PRIOR/"seal.json")
    assert previous.digest((PRIOR/"answers.jsonl").read_bytes())==old["answers"]
    prior={r["pack"]:r for r in map(json.loads,(PRIOR/"answers.jsonl").read_bytes().splitlines())}
    answers={r["id"]:r for r in map(json.loads,(HERE/"answers.jsonl").read_bytes().splitlines())}
    plan=load(HERE/"packs.json");cards=load(HERE/"cards.json.gz");gold=load(previous.OLD/"article-labels.json.gz")["rows"]
    assert list(answers)==plan["order"] and len(answers)==seal["unique"]
    rows=[]
    for q,c in cards.items():
        labels=set(gold[q]); paths=c["paths"]; pack=plan["cases"][q]; m=pack["modes"]
        digits={a:answers[m[a]]["digit"] for a in ARMS}
        historical=prior[pack["plain_pack"]]
        assert historical["prompt_sha256"]==pack["plain_token_sha256"] and historical["n_input"]==pack["plain_n_input"]
        digits["plain"]=historical["digit"]
        chosen={a:paths[d-1] if d else None for a,d in digits.items()}
        for k in ARMS:
            assert answers[m[k]]["n_input"]==pack["tokens_per_new_arm"]
        varied=len({tuple(v) for v in c["fields"]})>1
        if not varied:
            assert m["real"]==m["permuted"]
        if c["excerpt_status"]!="ok":
            assert len(set(m.values()))==1
        rows.append(dict(q=q,project=c["project"],selected=chosen,digits=digits,hit={a:int(p in labels) for a,p in chosen.items()},
                         has_gold=bool(labels&set(paths)),positive=any(isinstance(w,int) and w>0 for vs in c["fields"] for w in vs),varied=varied))
    slices={"all":rows,"available":[r for r in rows if r["has_gold"]],"varied":[r for r in rows if r["varied"]],
            "positive":[r for r in rows if r["positive"]]}
    report={}
    for name,sub in slices.items():
        report[name]=dict(n=len(sub),gold_available=sum(r["has_gold"] for r in sub),
                          hits={a:sum(r["hit"][a] for r in sub) for a in (*ARMS,"plain")},
                          comparisons={a+"-"+b:effect(sub,a,b) for a,b in PAIRS})
    result=dict(seed=SEED,bootstrap=10000,scopes=report,
                physical=dict(unique=len(answers),valid=sum(a["digit"] is not None for a in answers.values()),
                              issued_native=sum(x["n_input"] for x in answers.values()),output_tokens=sum(x.get("n_output",0) for x in answers.values()),
                              seconds_measured=sum(x.get("elapsed_s",0) for x in answers.values()),transport_retries=sum(len(x["transport_errors"]) for x in answers.values())),
                logical_input_tokens={a:sum(answers[plan["cases"][r["q"]]["modes"][a]]["n_input"] for r in rows) for a in ARMS},
                plain_tokens=sum(v["plain_n_input"] for v in plan["cases"].values()))
    previous.save(HERE/"per-task.json",rows)
    previous.save(HERE/"results.json",result)
    print("Physical",result["physical"],"hits",report["all"]["hits"],"primary",report["all"]["comparisons"]["real-permuted"])


if __name__=="__main__":
    main()
