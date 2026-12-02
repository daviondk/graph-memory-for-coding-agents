"""Grade sealed predictions with paired repository resampling."""
import argparse
from collections import Counter
import json
import random

import numpy as np
from run import HERE, ARMS, digest, pack, load

def panel(rows):
    out={}
    for arm in ARMS:
        a=np.array([r["metric"][arm] for r in rows])
        out[arm]={"hit1":int(a[:,0].sum()),"hit3":int(a[:,1].sum()),"mrr3":float(a[:,2].mean())}
    return dict(n=len(rows),repos=len({r["repo"] for r in rows}),oracle=sum(r["known"]>0 for r in rows),
                empty_pool=sum(r["pool"]==0 for r in rows),changed_order=sum(r["different_order"] for r in rows),
                changed_set=sum(r["different_set"] for r in rows),arms=out)
def contrast(rows):
    projects=sorted({r["repo"] for r in rows})
    groups={p:[r for r in rows if r["repo"]==p] for p in projects}
    sizes=np.array([len(groups[p]) for p in projects])
    rng=random.Random(74031)
    draws=np.array([rng.choices(range(len(projects)),k=len(projects)) for _ in range(20000)])
    denominators=sizes[draws].sum(axis=1)
    out={}
    for base in (m for m in ARMS if m!="mix_fifo"):
        parts={}
        for i,k in enumerate(("hit1","hit3","mrr3")):
            diff=lambda r:r["metric"]["mix_fifo"][i]-r["metric"][base][i]
            ds=np.array([sum(diff(r) for r in groups[p]) for p in projects])
            cs=ds[draws].sum(axis=1)/denominators
            flat=[diff(r) for r in rows]
            parts[k]=dict(delta=float(ds.sum()/sizes.sum()),ci95=np.quantile(cs,[.025,.975]).tolist(),
                          wins=sum(v>0 for v in flat),losses=sum(v<0 for v in flat),ties=sum(v==0 for v in flat),
                          positive_projects=int((ds>0).sum()),negative_projects=int((ds<0).sum()),
                          zero_projects=int((ds==0).sum()))
        out[base]=parts
    return out
def main():
    pred=load("predictions.json.gz");obs=load("feedback.json.gz")
    ledger=load("ledger.json.gz");store=load("storage.json.gz")
    assert pred["arms"]==list(ARMS)
    late={i:(repo,state) for repo,i,phase,state in ledger["rows"] if phase=="late"};seen=set()
    rows=[];chain="0"*64;last={}
    for r,e in zip(pred["rows"],obs,strict=True):
        chain=digest(bytes.fromhex(chain)+pack(r))
        repo,iid,word_hash,pool,predicted,cost=r;i2,gold,known=e;gold=set(gold)
        assert iid==i2 and iid not in seen and repo==late[iid][0]
        seen.add(iid);pr=int(iid.rsplit("-",1)[1]);assert pr>last.get(repo,-1);last[repo]=pr
        assert bool(gold)==(late[iid][1]=="submitted") and known<=min(pool,len(gold))
        assert predicted[0][:1]==predicted[3][:1]==predicted[4][:1]
        metric={}
        for a,p,c in zip(ARMS,predicted,cost,strict=True):
            assert len(p)==len(set(p))==min(3,pool)
            assert c[0]>=0 and c[1]<=80*c[0]
            rr=next((i for i,v in enumerate(p,1) if v in gold),0)
            metric[a]=(int(rr==1),int(rr>0),1/rr if rr else 0)
        rows.append(dict(iid=iid,repo=repo,scored=bool(gold),metric=metric,known=known,pool=pool,cost=cost,
                         different_set=set(predicted[0])!=set(predicted[3]),different_order=predicted[0]!=predicted[3]))
    assert chain==pred["chain"] and len(obs)==len(rows)
    main=[r for r in rows if r["scored"]];groups=Counter(r["repo"] for r in main)
    largest=min(groups,key=lambda p:(-groups[p],p))
    rest=[r for r in main if r["repo"]!=largest]
    costs={arm:dict(query_card_reads=np.array([r["cost"][j] for r in rows]).sum(axis=0).tolist(),
                    candidate_path_reads_min=sum(r["pool"] for r in rows)) for j,arm in enumerate(ARMS)}
    state={p:dict(v) for p,v in store.items()}
    files=("PROTOCOL_RU.md","run.py","predictions.json.gz","feedback.json.gz","ledger.json.gz","storage.json.gz")
    return dict(meta=ledger["meta"],late_status=dict(Counter(v[1] for v in late.values())),
                warm_status=dict(Counter(z[3] for z in ledger["rows"] if z[2]=="warm")),chain=chain,
                seed=74031,bootstrap_reps=20000,primary=panel(main),all_predictions=panel(rows),paired=contrast(main),
                large_project=dict(repo=largest,n=groups[largest],share=groups[largest]/len(main)),
                without_largest=panel(rest),per_project={p:panel([r for r in main if r["repo"]==p]) for p in sorted(groups)},
                costs=costs,final_storage=state,sha256={p:digest((HERE/p).read_bytes()) for p in files})
if __name__=="__main__":
    ar=argparse.ArgumentParser();ar.add_argument("--verify",action="store_true");args=ar.parse_args()
    res=main();out=(json.dumps(res,sort_keys=True,indent=2,ensure_ascii=True)+"\n").encode()
    file=HERE/"results.json"
    if args.verify:assert file.read_bytes()==out
    else:file.write_bytes(out)
    print(json.dumps({k:res[k] for k in ("primary","paired","large_project","without_largest","costs")},indent=2))
