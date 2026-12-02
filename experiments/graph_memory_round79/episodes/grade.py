"""Join the fixed benchmark projection only after the forecast seal; calculate task-blocked metrics."""
from collections import Counter
import argparse
import numpy as np
from predict import HERE,SYSTEMS,KINDS,WINDOWS,get,author_functions,previous,predict

GOLD_SHA=previous.load(previous.OLD/"label_manifest.json")["release_file_sha256"]
ARMS=("linked","union","majority","size_hash","last","early")
SEED=790522


def project():
    release=get("data/benchmark.json",GOLD_SHA).json()
    inputs=previous.load(HERE/"inputs.json.gz")
    labels={}
    for info in inputs:
        k,i=info["window"],info["id"]
        ref=release[k][i]
        labels[i]=dict(window=k,base_commit=ref["base_commit"],**{a:sorted(set(ref[a] or [])) for a in KINDS})
    assert len(labels)==26
    previous.save(HERE/"labels.json.gz",labels,False)
    return labels


def safe_ratio(num,den):
    return np.divide(num,den,out=np.zeros_like(num,dtype=float),where=den!=0)


def micro(a):
    t,p,n=a.T
    return dict(P=safe_ratio(t,t+p),R=safe_ratio(t,t+n),F1=safe_ratio(2*t,2*t+p+n))


def metrics(triples):
    t,p,n=map(int,triples.sum(axis=0))
    return dict(TP=t,FP=p,FN=n,P=t/(t+p) if t+p else 0,R=t/(t+n) if t+n else 0,
                F1=2*t/(2*t+p+n) if 2*t+p+n else 0,pred=t+p,all_gold=int((triples[:,2]==0).sum()),n=len(triples))


def interval(x):
    return [float(v) for v in np.quantile(x,[.025,.975])]


def per_panel(records,gold,ref_function):
    eligible=[r for r in records if gold[r["id"]][r["kind"]]]
    assert len({r["id"] for r in records})==len(records)
    by_year={y:[j for j,t in enumerate(eligible) if t["window"]==y] for y in WINDOWS}
    rng=np.random.default_rng(SEED)
    parts=[rng.choice(c,size=(10000,len(c)),replace=True) for c in by_year.values() if c]
    draws=np.concatenate(parts,axis=1)
    target={r["id"]:set(gold[r["id"]][r["kind"]]) for r in eligible}
    arms={};boot={};raw=[];answers={}
    for arm in ARMS:
        outputs={r["id"]:set(r["arms"][arm]) for r in eligible}
        answers[arm]=outputs
        counts=[]
        for r in eligible:
            key=r["id"]
            pred=outputs[key];truth=target[key]
            tp=len(pred & truth); fp=len(pred-truth);fn=len(truth-pred)
            counts.append((tp,fp,fn))
            raw.append([r["window"],key,r["system"],r["kind"],arm,tp,fp,fn])
        arr=np.array(counts,dtype=int)
        m=metrics(arr)
        if ref_function:
            # Give the authors' function the entire registered panel including empty-gold tasks.
            all_pred={r["id"]:set(r["arms"][arm]) for r in records}
            all_gold={r["id"]:set(gold[r["id"]][r["kind"]]) for r in records}
            author=ref_function(all_pred,all_gold)
            assert all(abs(m[k]-x)<1e-12 for k,x in author.items())
        boot[arm]=micro(arr[draws].sum(axis=1))
        m["ci"]={k:interval(v) for k,v in boot[arm].items()}
        m["changes_vs_union"]=sum(r["arms"][arm]!=r["arms"]["union"] for r in records)
        arms[arm]=m
    cmp={}
    for arm in ARMS:
        strict=answers["linked"];other=answers[arm]
        cmp[arm]=dict(delta=arms["linked"]["F1"]-arms[arm]["F1"],
                       ci=interval(boot["linked"]["F1"]-boot[arm]["F1"]),
                       changed=sum(strict[i]!=other[i] for i in target),
                       hits_gained=sum(len((strict[i]-other[i])&target[i]) for i in target),
                       hits_lost=sum(len((other[i]-strict[i])&target[i]) for i in target))
    cost={k:sum(r["counts"][k] for r in records) for k in records[0]["counts"]}
    cost["runs_full"]=3*len(records)
    cost["early_stops"]=sum(r["counts"]["runs_early"]==2 for r in records)
    cost["early_changes"]=sum(r["arms"]["early"]!=r["arms"]["linked"] for r in records)
    return dict(registered=len(records),eligible=len(eligible),arms=arms,linked_minus=cmp,archive=cost),raw


def evaluate(verify):
    predict(True)
    labels=previous.load(HERE/"labels.json.gz") if verify else project()
    frozen=previous.load(HERE/"predictions.json.gz")
    source=previous.load(HERE/"inputs.json.gz")
    assert set(labels)=={r["id"] for r in frozen}
    assert all(labels[r["id"]]["window"]==r["window"] for r in frozen)
    official=None if verify else author_functions()["micro"]
    result={};raw=[]
    for system in SYSTEMS:
        matches=Counter()
        for row in source:
            for commit in row["attempts"][system]["commit"]:
                matches["same" if commit==labels[row["id"]]["base_commit"] else "different"]+=1
        result[system]=dict(run_commit_matches_benchmark=dict(matches))
        for kind in KINDS:
            panel=[r for r in frozen if r["system"]==system and r["kind"]==kind]
            output,rows=per_panel(panel,labels,official)
            raw.extend(rows)
            by_window={w:per_panel([r for r in panel if r["window"]==w],labels,official)[0] for w in WINDOWS}
            result[system][kind]=dict(**output,by_window=by_window)
    previous.save(HERE/"scores.json.gz",raw,verify)
    previous.save(HERE/"results.json.gz",result,verify)
    receipt=dict(source_sha256=GOLD_SHA,labels_sha256=previous.sha256((HERE/"labels.json.gz").read_bytes()).hexdigest(),
                 scorer_sha256=previous.load(HERE/"seal.json")["scorer_sha256"],official_micro_checks=96)
    previous.save(HERE/"evaluation.json",receipt,verify)
    for system in SYSTEMS:
        for kind in KINDS:
            p=result[system][kind]
            print(system,kind,p["eligible"],{a:round(v["F1"],5) for a,v in p["arms"].items()},
                  "linked-union",p["linked_minus"]["union"],"archive",p["archive"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    evaluate(cli.parse_args().verify)
