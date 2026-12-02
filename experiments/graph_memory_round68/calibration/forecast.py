"""Only released observables and the separate dev overlay are read. Fit each held-out-repository fold."""
import os
for variable in ("OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","OMP_NUM_THREADS"):
    os.environ[variable]="1"
import argparse
from hashlib import sha256
from math import log,log1p
import numpy as np
from pathlib import Path
import sys
from prepare_dev import HERE,EXP,dev,read,write
sys.path.insert(0,str(EXP/"graph_memory_round63/path_control"))
from rank import similarity,build_row

TYPES=("code2test","comment2context","edit2ripple","trace2code")
MODELS=("learned_path","learned_graph","learned_placebo")
PATH_NAMES=("log_rank","reciprocal_rank","same_stem","stem_dice","directory_suffix","directory_dice",
            "directory_prefix","path_vote","visible_anchor_rank","visible_events_rank")
GRAPH_NAMES=("supported","log_votes","history_vote","event_share")

def names(model):
    base=PATH_NAMES if model=="learned_path" else PATH_NAMES+GRAPH_NAMES
    return list(base)+[t+"/"+s for t in TYPES for s in base]

def votes(values,positive):
    return [9/(9+sum(v>w for v in values)) if positive(w) else 0 for w in values]

def feature_set(q,row):
    paths=row["paths"];anchors=set(row["anchors"]);active=[i for i,p in enumerate(paths) if p not in anchors]
    sims=[max((similarity(paths[i],a) for a in anchors),default=(0,)*5) for i in active]
    past=[(sha,indices) for hist in row["events"] for sha,_,indices in hist]
    totals=[sum(i in idx for _,idx in past) for i in active]
    distinct=len({sha for sha,_ in past})
    vp=votes(sims,any);vh=votes(totals,bool)
    base=[];graph=[]
    for j,i in enumerate(active):
        r=i+1;a,b,c,d,e=sims[j]
        z=log(21/r)/log(21)
        base.append([z,9/(8+r),a,float(b),c/(1+c),float(d),e/(1+e),vp[j],z*bool(anchors),z*bool(past)])
        g=totals[j];freq=len({sha for sha,idx in past if i in idx})
        graph.append([int(g>0),log1p(g)/log(65),vh[j],freq/distinct if distinct else 0])
    fake=list(graph)
    for band in range(4):
        members=[j for j,i in enumerate(active) if i//5==band]
        members.sort(key=lambda j:(sha256((q+"\0"+paths[active[j]]).encode()).digest(),active[j]))
        for x,y in zip(members,members[1:]+members[:1]):
            fake[x]=graph[y]
    data={}
    for model,g in (("learned_path",None),("learned_graph",graph),("learned_placebo",fake)):
        basic=np.array(base,dtype=np.float64).reshape(len(active),len(PATH_NAMES))
        if g is not None:
            basic=np.hstack([basic,np.array(g,dtype=np.float64).reshape(len(active),len(GRAPH_NAMES))])
        data[model]=np.hstack([basic]+[basic if t==row["kind"] else np.zeros_like(basic) for t in TYPES])
    prior=-np.log(np.asarray(active,dtype=np.float64)+1)
    return dict(indices=active,features=data,prior=prior,positive_history=any(totals),visible=bool(past),anchors=len(anchors))

def training_pairs(features,labels,repo,pool,model):
    xs=[];bs=[];ws=[];used=[];excluded={}
    train_ids=sorted(q for q in labels if pool[q]["repo"]!=repo)
    for q in train_ids:
        pos=set(labels[q]);x=features[q];ids=x["indices"]
        a=[i for i,p in enumerate(ids) if p in pos];b=[i for i,p in enumerate(ids) if p not in pos]
        if not a or not b:
            excluded[q]="no_mobile_positive" if not a else "no_mobile_negative"
            continue
        ii=np.repeat(a,len(b));jj=np.tile(b,len(a))
        xx=x["features"][model]
        xs.append(xx[ii]-xx[jj]);bs.append(x["prior"][ii]-x["prior"][jj]);ws.append(np.full(len(ii),1/len(ii)))
        used.append(q)
    assert all(dev(q) and pool[q]["repo"]!=repo for q in train_ids) and len(used)+len(excluded)==len(train_ids)
    return np.vstack(xs),np.concatenate(bs),np.concatenate(ws),dict(eligible=train_ids,fitted=used,excluded=excluded)

def optimize(x,offset,weight):
    n=x.shape[1];b=np.zeros(n);ident=np.eye(n)
    def loss(params):
        return float(np.sum(weight*np.logaddexp(0,-(offset+x@params)))+params@params/2)
    for iteration in range(61):
        z=offset+x@b
        p=np.exp(-np.logaddexp(0,z))
        g=b-x.T@(weight*p);maxg=float(max(abs(g)))
        if maxg<1e-7 or iteration==60:
            assert maxg<1e-7,(iteration,maxg)
            return b,dict(iterations=iteration,max_abs_grad=maxg,loss=loss(b),pair_count=len(offset))
        h=ident+x.T@((weight*p*(1-p))[:,None]*x)
        direction=np.linalg.solve(h,g);step=1.;current=loss(b)
        while loss(b-step*direction)>current-1e-4*step*float(g@direction):
            step/=2
            if step<1e-9:
                # A floating-point tie in the final quadratic step cannot improve the displayed objective.
                assert maxg<1e-6
                step=1
                break
        b-=step*direction

def predictions(x,weights):
    mobile=x["indices"];result={}
    for model in MODELS:
        vals=x["prior"]+x["features"][model]@np.asarray(weights[model]["theta"])
        order=iter(mobile[j] for j in sorted(range(len(mobile)),key=lambda j:(-vals[j],mobile[j])))
        allowed=set(mobile)
        result[model]=[next(order) if i in allowed else i for i in range(20)]
    return result

def main(verify):
    dispatch=EXP/"graph_memory_round64/dispatch";adir=EXP/"graph_memory_round67/admission"
    files=[HERE/n for n in ("PROTOCOL_RU.md","forecast.py","prepare_dev.py","training-labels.json.gz")]
    files += [dispatch/(t+"-inputs.json.gz") for t in ("base4","base06")]
    files += [adir/"oko-inputs.json.gz",EXP/"graph_memory_round63/path_control/rank.py"]
    panels=read(adir/"oko-inputs.json.gz")
    panels.update({t:read(dispatch/(t+"-inputs.json.gz")) for t in ("base4","base06")})
    pool=panels["base4"];labels=read(HERE/"training-labels.json.gz")
    assert set(labels)=={q for q in pool if dev(q)} and len(labels)==164
    held=sorted(set(pool)-set(labels));assert len(held)==181
    devx={q:feature_set(q,pool[q]) for q in labels}
    folds={}
    for repo in sorted({pool[q]["repo"] for q in held}):
        f={}
        for model in MODELS:
            xs,bs,ws,roster=training_pairs(devx,labels,repo,pool,model)
            theta,stats=optimize(xs,bs,ws)
            f[model]=dict(theta=theta.tolist(),stats=stats)
            if "training" not in f:
                f["training"]=roster
            assert roster==f["training"]
        folds[repo]=f
    ranks={}
    for tag,panel in panels.items():
        rows={}
        for q in held:
            r=panel[q]
            # Oko's input export omits task type. Join the publisher's immutable task type by ID.
            r=dict(r,kind=pool[q]["kind"])
            assert r["repo"]==pool[q]["repo"] and r["base"]==pool[q]["base"]
            x=feature_set(q,r);orders=predictions(x,folds[r["repo"]]);existing=build_row(q,r)[0]
            orders.update({m:existing[m] for m in ("native","path","history","path_history")})
            for o in orders.values():
                assert sorted(o)==list(range(20))
            rows[q]=dict(orders=orders,repo=r["repo"],kind=r["kind"],mobile=len(x["indices"]),
                         positive_history=x["positive_history"],visible=x["visible"])
        ranks[tag]=rows
    obj=dict(folds=folds,features={m:names(m) for m in MODELS},numpy=np.__version__)
    for n,v in (("weights.json.gz",obj),("ranks.json.gz",ranks)):
        p=HERE/n
        if verify:
            assert read(p)==v,n
        else:
            write(p,v)
        files.append(p)
    seal=dict(sha256={p.relative_to(EXP).as_posix():sha256(p.read_bytes()).hexdigest() for p in files},
              published_dev=len(labels),heldout=len(held),heldout_repos=len(folds),panels=sorted(panels),
              training_access="training-labels.json.gz only; 164 official development IDs")
    if verify:
        assert read(HERE/"seal.json")==seal
    else:
        write(HERE/"seal.json",seal)
    print("sealed",len(folds),"test-repository folds,",len(held),"held-out rows per system")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
