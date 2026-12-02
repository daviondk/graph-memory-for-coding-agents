"""Evaluate pruned search/read features and a streaming materialized view of the same state."""
import argparse
from bisect import bisect_right
from collections import Counter
import gzip
import json
from math import log1p
from pathlib import Path
import sys
import os
os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np


HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import model
import study


ARMS={"Core":(0,1,2,3),"S":tuple(range(8)),"R":(0,1,2,3,8,9),"SR":tuple(range(10))}
CONTRASTS={"R_given_S":("SR","S"),"S_given_R":("SR","R"),"R_given_core":("R","Core"),
           "S_given_core":("S","Core"),"interaction":("SR","S","Core","R")}


class State:
    """One bounded-size record per observed file, independent of the number of repeated hits."""
    def __init__(self):
        self.searches=0
        self.files={}
        self.reads={}

    def write(self,row):
        self.searches+=1
        for pos,f in enumerate(row,1):
            old=self.files.get(f)
            self.files[f]=(self.searches,pos,len(row),min(old[3],pos) if old else pos,old[4]+1 if old else 1)

    def confirm(self,start,f):
        count,latest=self.reads.get(f,(0,-1))
        self.reads[f]=(count+1,max(start,latest))

    def matrix(self):
        ordered=sorted(self.files,key=lambda f:(-self.files[f][0],self.files[f][1]))
        reads=sorted(self.reads,key=lambda f:-self.reads[f][1])
        rr={f:i for i,f in enumerate(reads,1)}
        vals=[]
        for rank,f in enumerate(ordered,1):
            idx,last,width,best,count=self.files[f]
            age=self.searches-idx
            vals.append((int(age==0),1/(1+age),log1p(age),log1p(count),1/last,
                         1/best,1/width,1/rank,log1p(self.reads.get(f,(0,0))[0]),
                         1/rr[f] if f in rr else 0))
        return ordered,np.array(vals,dtype=float).reshape(len(ordered),len(model.FLAT))


def views(raw):
    searches,opens=raw
    first=searches[0][0] if searches else float("inf")
    receipts=sorted((end,start,f) for start,end,f in opens if start>first)
    starts=[s for s,e,f in opens]
    state=State()
    next_read=0
    prefix=[]
    stats=Counter()
    slices=[]
    for i,(t,row) in enumerate(searches):
        while next_read<len(receipts) and receipts[next_read][0]<t:
            end,start,f=receipts[next_read]
            state.confirm(start,f)
            next_read+=1
        state.write(row)
        pool,x=state.matrix()
        prefix.append(row)
        observed=[f for s,e,f in opens if first<s and e<t]
        back,rebuilt,_,_=model.encode(prefix,observed)
        assert pool==back and np.array_equal(x,rebuilt[:,:len(model.FLAT)])
        stats.update(searches=1,incidences=len(row),candidate_rows_verified=len(pool))
        stop=searches[i+1][0] if i+1<len(searches) else float("inf")
        j=bisect_right(starts,t)
        if j<len(opens) and starts[j]<stop:
            target=opens[j][2]
            slices.append((t,starts[j],x,pool.index(target) if target in pool else -1))
    for end,start,f in receipts[next_read:]:
        state.confirm(start,f)
    stats.update(search_keys=len(state.files),read_keys=len(state.reads),confirmed_receipts=len(receipts))
    return slices,dict(stats)


def paired_delta(active,ids,draw,coefficients):
    weights=[1,-1,1,-1][:len(coefficients)]
    denom=np.bincount(ids)[draw].sum(1)
    result={}
    for metric in ("hit","rr60"):
        scores=sum(w*study.ratio(active,a,metric) for w,a in zip(weights,coefficients))
        totals=np.bincount(ids,weights=scores)
        est=totals[draw].sum(1)/denom
        result[metric]=dict(mean=float(scores.mean()),ci95=np.quantile(est,[.025,.975]).tolist(),
                            projects_positive=int((totals>1e-12).sum()),projects_negative=int((totals< -1e-12).sum()),
                            projects_tied=int((abs(totals)<=1e-12).sum()))
    return result


def summarize(tasks):
    result={}
    for panel in study.TEST:
        cohort=[r for r in tasks.values() if r["panel"]==panel]
        active=[r for r in cohort if r["counts"]["targets"]]
        groups=sorted({r["project"] for r in active})
        ids=[groups.index(r["project"]) for r in active]
        draw=np.random.default_rng(870417).integers(len(groups),size=(10000,len(groups)))
        info=Counter()
        for r in cohort:
            info.update(r["counts"])
        result[panel]=dict(counts=info,arms={
            a:dict(hit=sum(r["arms"][a]["hit"] for r in active),
                   task_hit=float(study.ratio(active,a,"hit").mean()),
                   task_mrr=float(study.ratio(active,a,"rr60").mean())) for a in ARMS},
            contrasts={k:paired_delta(active,ids,draw,p) for k,p in CONTRASTS.items()})
    return result


def persist(name,obj,verify):
    path=HERE/name
    if verify:
        stored=study.json_input(path)
        # Compare floating statistics with a tight deterministic absolute tolerance.
        def equal(a,b):
            if isinstance(a,dict):
                return set(a)==set(b) and all(equal(a[k],b[k]) for k in a)
            if isinstance(a,list):
                return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
            if isinstance(a,float):
                return bool(np.isclose(a,b,rtol=0,atol=1e-7))
            return a==b
        assert equal(stored,obj),name
    else:
        body=(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
        with path.open("xb") as h:
            h.write(gzip.compress(body,mtime=0) if path.suffix==".gz" else body)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    raw,meta,files=study.inputs()
    study.check_splits(meta)
    known=study.json_input(HERE.parent/"queries.json.gz")
    data={}
    state_rows={}
    train=[]
    for sid,ev in sorted(raw.items()):
        panel=meta[sid]["panel"]
        items,work=views(ev)
        state_rows[sid]={"panel":panel,**work}
        if panel in study.TRAIN:
            train.extend((x,truth) for t,s,x,truth in items if truth>=0)
        else:
            data[sid]=items
    fits={}
    weights={}
    for a,cols in ARMS.items():
        subset=[(x[:,cols],truth) for x,truth in train]
        weights[a],log=model.fit(subset,len(cols))
        fits[a]=dict(features=[model.FLAT[i] for i in cols],weights=weights[a].tolist(),fit=log)
    original=study.json_input(HERE.parent/"results.json")
    assert np.allclose(weights["SR"],[original["train"]["fits"]["Flat"]["weights"][f] for f in model.FLAT],
                       rtol=0,atol=1e-7)
    cases={}
    labels={}
    for sid,items in data.items():
        arms={a:Counter(hit=0,rr60=0) for a in ARMS}
        total=Counter(targets=len(items))
        logs=[]
        assert len(items)==len(known[sid])
        for (t,s,x,target),prior in zip(items,known[sid]):
            ranks={}
            for a,cols in ARMS.items():
                scores=x[:,cols]@weights[a]
                top=np.argsort(-scores,kind="stable")[:5]
                rank=study.target_rank(top,target)
                ranks[a]=rank
                arms[a]["hit"]+=rank>0
                arms[a]["rr60"]+=60//rank if rank else 0
            assert prior[:3]==[t,s,len(x)] and ranks["SR"]==prior[7]
            for label,(a,b,*extra) in CONTRASTS.items():
                if not extra:
                    total[label+"_wins"]+=ranks[a]>0 and ranks[b]==0
                    total[label+"_losses"]+=ranks[a]==0 and ranks[b]>0
            logs.append([t,s,*ranks.values()])
        cases[sid]=dict(panel=meta[sid]["panel"],project=meta[sid]["project"],task=meta[sid]["task"],
                        counts=total,arms=arms)
        labels[sid]=logs
    summary=summarize(cases)
    checks={}
    for p in sorted(study.TRAIN|set(study.TEST)):
        group=[r for r in state_rows.values() if r["panel"]==p]
        counts=Counter()
        for r in group:
            counts.update({k:v for k,v in r.items() if k!="panel"})
        checks[p]=dict(sessions=len(group),counts=counts)
    report=dict(inputs=files,training=fits,evaluations=summary,streaming=checks)
    for name,obj in (("results.json",report),("tasks.json.gz",cases),("queries.json.gz",labels),("state.json.gz",state_rows)):
        persist(name,obj,args.verify)
    for p,cell in summary.items():
        print(p,{a:v["hit"] for a,v in cell["arms"].items()},cell["contrasts"]["R_given_S"])


if __name__=="__main__":
    main()
