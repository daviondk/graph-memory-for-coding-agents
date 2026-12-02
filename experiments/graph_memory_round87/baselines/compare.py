"""Replay older heuristics at exact decision clocks, fit no new features on the test data."""
import argparse
from bisect import bisect_left
from collections import Counter
import gzip
import importlib.util
import json
from pathlib import Path
import numpy as np


HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
spec = importlib.util.spec_from_file_location("cross_agent_eval",ROUND/"cross_agent/evaluate.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
ranker, mixtures = tool.ranker, tool.mixtures
CLOCK = ROUND.parent/"graph_memory_round86/adaptive_read/correction"
PANELS = ("Spring0","Spring1","Spring2","Spring3","July3","July4")


def simulate(data, errors, weights):
    searches, opens = data
    times = [t for t, _ in searches]
    windows = [[row, []] for _,row in searches]
    receipts = [[t, []] for t,_ in searches]
    for s,e,f in opens:
        i = bisect_left(times,s)-1
        if i >= 0:
            windows[i][1].append((s,f))
            receipts[i][1].append([s,e,True])
    for s,e in errors:
        i = bisect_left(times,s)-1
        if i >= 0:
            receipts[i][1].append([s,e,False])
    for _, attempts in receipts:
        attempts.sort(key=lambda r:r[0])
    _, forecasts = mixtures.simulate(windows,receipts)
    metrics = {m:Counter() for m in set(mixtures.METHODS)|{"Latest","Blend","Frequency","Position","Flat"}}
    labels = []
    for i,(cut,target,idx,X,freq,position,width) in enumerate(ranker.forecasts(data)):
        assert forecasts[i][0] == cut and (target[2]+1 if target else None)==forecasts[i][5]
        if target is None:
            continue
        file=target[2]
        ranks = {m:(ordered.index(file+1)+1 if file+1 in ordered else 0)
                 for m,ordered in zip(mixtures.METHODS,forecasts[i][4])}
        assert ranks["Search"]==(idx+1 if 0<=idx<5 else 0)
        visible = [f for s,e,f in opens if times[0]<s and e<cut]
        control,_ = mixtures.confirm.study.candidates([r for t,r in searches[:i+1]],visible)
        assert ranks["Search"]==(control["Search"].index(file)+1 if file in control["Search"] else 0)
        ranks.update(Latest=(idx+1 if 0<=idx<min(5,width) else 0), Frequency=ranker.target_rank(freq,idx),
                     Position=ranker.target_rank(position,idx),
                     Blend=(control["Blend"].index(file)+1 if file in control["Blend"] else 0),
                     Flat=ranker.target_rank(np.argsort(-(X[:,:len(weights)] @ weights),kind="stable"),idx))
        for m,k in ranks.items():
            metrics[m].update(hit=int(k>0),rr60=60//k if k else 0)
        labels.append([cut,target[0],*[ranks[m] for m in sorted(ranks)]])
    return {"targets":len(labels),"methods":metrics},labels


def rates(r,m):
    return [r["methods"][m].get("hit",0)/r["targets"],r["methods"][m].get("rr60",0)/(60*r["targets"])]


def measure():
    raw,meta,_=ranker.inputs()
    other=tool.read(CLOCK/"other_starts.json.gz")
    weights=tool.read(ROUND/"ranking/results.json")["train"]["fits"]["Flat"]["weights"]
    w=np.asarray([weights[k] for k in ranker.FLAT])
    expected=tool.read(ROUND/"ranking/tasks.json.gz")
    tasks,log={},{}
    for sid,v in sorted(meta.items()):
        if v["panel"] not in PANELS:
            continue
        item,log[sid]=simulate(raw[sid],other[sid],w)
        item.update(project=v["project"],panel=v["panel"],task=v["task"])
        native=v["layers"]["native"]
        assert item["targets"]==native.get("targets",0)
        for arm in ("Latest","Search","Blend"):
            assert item["methods"][arm].get("hit",0)==native.get(arm,0)
        if sid in expected:
            assert item["methods"]["Flat"].get("hit",0)==expected[sid]["arms"]["Flat"].get("hit",0)
        tasks[sid]=item
    order=sorted(next(iter(tasks.values()))["methods"])
    train=[r for r in tasks.values() if r["panel"] in ranker.TRAIN and r["targets"]]
    training={m:np.mean([rates(r,m) for r in train],axis=0).tolist() for m in order if m!="Flat"}
    best=min(training,key=lambda m:(-training[m][0],-training[m][1],m))
    summaries={}
    for panel in ("July4","July3"):
        subset=[r for r in tasks.values() if r["panel"]==panel and r["targets"]]
        groups=sorted({r["project"] for r in subset})
        ids=[groups.index(r["project"]) for r in subset]
        draws=np.random.default_rng(870919).integers(len(groups),size=(10000,len(groups)))
        den=np.bincount(ids)[draws].sum(1)
        scores,contrasts={},{}
        flat=np.asarray([rates(r,"Flat") for r in subset])
        for m in order:
            value=np.asarray([rates(r,m) for r in subset])
            scores[m]=dict(hits=sum(r["methods"][m]["hit"] for r in subset),means=value.mean(0).tolist())
            delta=flat-value
            d={}
            for i,k in enumerate(("hit","mrr")):
                bs=np.bincount(ids,weights=delta[:,i])[draws].sum(1)/den
                d[k]=dict(mean=float(delta[:,i].mean()),ci95=np.quantile(bs,[.025,.975]).tolist())
            contrasts[m]=d
        summaries[panel]=dict(targets=sum(r["targets"] for r in subset),active=len(subset),projects=len(groups),
                               scores=scores,flat_minus=contrasts)
    return {"results.json":{"training":training,"selected":best,"evaluations":summaries},
            "tasks.json.gz":tasks,"forecasts.json.gz":{"order":order,"sessions":log}}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if not __debug__:
        cli.error("run without -O")
    for name,obj in measure().items():
        body=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
        p=HERE/name
        if args.collect:
            with p.open("xb") as f: f.write(gzip.compress(body,mtime=0) if name.endswith(".gz") else body)
        assert tool.read(p)==json.loads(body)
        print(name,p.stat().st_size)
