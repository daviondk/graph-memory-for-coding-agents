"""Reproduce the authors' graded recall of each sealed session ranking."""
import argparse
from collections import Counter
import json
from random import Random
from statistics import mean
from source import BASE,DATA,hashes,read,retrieve,write
from predict import ARMS,decode,design,native,verify


def extract_labels():
    name=DATA+"queries.json"
    raw=retrieve(BASE+name,8000)
    assert hashes(raw)==read("sources.json")["files"][name]
    return {r["id"]:dict(type=r["type"],goldSessionIds=r["goldSessionIds"]) for r in json.loads(raw)}


def calculate(x,labels,ranks):
    observed=native(x,labels,ranks)
    tasks={}
    quantities=("precision","recall","all","hit")
    for q in x["questions"]:
        uid=q["id"]
        row=observed[uid]
        gold=set(labels[uid]["goldSessionIds"])
        assert gold and all(p in {s["id"] for s in x["sessions"]} for p in gold)
        assert row["Grep"]==ranks[uid]["Grep"][0] and row["BM25"]==ranks[uid]["BM25"][0]
        methods={}
        for arm,orders in ranks[uid].items():
            methods[arm]={}
            for k in (1,5):
                samples=[]
                for i,seq in enumerate(orders):
                    assert len(set(seq))==len(seq) and len(seq)<=5
                    found=len(set(seq[:k])&gold)
                    manual=[bool(found),found/k,found/len(gold),int(found==len(gold)),len(seq[:k])]
                    assert row["scores"][arm][str(k)][i]==manual
                    samples.append(dict(precision=manual[1],recall=manual[2],all=manual[3],hit=int(manual[0])))
                methods[arm][str(k)]=dict(samples=samples,**{v:mean(r[v] for r in samples) for v in quantities})
        tasks[uid]=dict(type=labels[uid]["type"],gold=len(gold),methods=methods)
    report={}
    for arm in ("Link","Raw","Shuffled","Grep","BM25"):
        report[arm]={}
        for k in ("1","5"):
            report[arm][k]={v:mean(r["methods"][arm][k][v] for r in tasks.values()) for v in quantities}
    pairs={}
    for control in ("Raw","Shuffled","Grep","BM25"):
        for k,metric in (("1","hit"),("5","recall"),("5","all")):
            ds=[r["methods"]["Link"][k][metric]-r["methods"][control][k][metric] for _,r in sorted(tasks.items())]
            rng=Random(820412)
            samples=sorted(sum(rng.choices(ds,k=len(ds)))/len(ds) for _ in range(10000))
            pairs[f"Link-{control}/{metric}@{k}"]=dict(delta=mean(ds),ci=[samples[249],samples[9749]],
                                                        wins=sum(d>0 for d in ds),losses=sum(d<0 for d in ds),ties=ds.count(0))
    calls=read("calls.json.gz")
    design_map={k:docs for k,docs,_ in design(x)}
    work={}
    for arm in ARMS:
        rows=[(k,v) for k,v in calls.items() if k.split("/")[-1]==arm]
        work[arm]=dict(calls=len(rows),input=sum(v["request_tokens"] for k,v in rows),output=sum(v["output_tokens"] for k,v in rows),
                       elapsed_s=round(sum(v["seconds"] for k,v in rows),6),repaired=sum(decode(v["text"],design_map[k])[1] for k,v in rows),
                       incomplete=sum(v["model_input"] is None for k,v in rows),transport_errors=sum(len(v["errors"]) for k,v in rows),
                       top1_varies=sum(len({t[0] for t in arms[arm]})>1 for arms in ranks.values()))
    return tasks,dict(methods=report,contrasts=pairs,work=work,questions=len(tasks),sessions=len(x["sessions"]),
                      by_gold_count=dict(Counter(str(row["gold"]) for row in tasks.values())))


def run(check=False,upstream=False):
    verify()
    if not check or upstream:
        write("labels.json.gz",extract_labels(),check)
    tasks,result=calculate(read("inputs.json.gz"),read("labels.json.gz"),read("predictions.json.gz"))
    write("scores.json.gz",tasks,check)
    write("results.json",result,check)
    print(result["contrasts"]["Link-Raw/hit@1"])
    print({m:(v["1"]["hit"],v["5"]["recall"]) for m,v in result["methods"].items()})


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--upstream",action="store_true")
    args=cli.parse_args()
    run(args.verify,args.upstream)
