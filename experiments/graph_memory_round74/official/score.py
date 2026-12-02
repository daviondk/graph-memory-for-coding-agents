"""Independent old-side official path grader for previously sealed retrieval policies."""
import argparse
from collections import Counter
import json
from pathlib import Path
import random
import sys

import numpy as np
from predict import HERE, BASE,SOTA,ARMS,digest,load,pl,write

def panel(rows):
    out={}
    for arm in (*ARMS,"four_card_fill"):
        scores=[r["m"][arm] for r in rows];mat=np.array(scores)
        out[arm]=dict(hit1=int(mat[:,0].sum()),hit3=int(mat[:,1].sum()),mrr3=float(mat[:,2].mean()),
                      found_gold=int(mat[:,3].sum()),slots=int(mat[:,4].sum()))
    return dict(n=len(rows),repos=len({r["repo"] for r in rows}),official_gold=sum(r["gold_n"] for r in rows),
                pool_oracle=sum(r["known"]>0 for r in rows),eligible_oracle=sum(r["known"]>0 and r["status"]=="ok" for r in rows),
                known_gold=sum(r["known"] for r in rows),changed_order=sum(r["diff_order"] for r in rows),
                changed_set=sum(r["diff_set"] for r in rows),arms=out)
def contrasts(rows):
    groups=sorted({r["repo"] for r in rows})
    buckets=[[r for r in rows if r["repo"]==p] for p in groups]
    sizes=np.array(list(map(len,buckets)));rng=random.Random(74037)
    indices=np.array([rng.choices(range(len(groups)),k=len(groups)) for _ in range(20000)])
    denominator=sizes[indices].sum(axis=1)
    output={}
    for base in ("frequency","fifo2","archive","mix_recent","four_card_fill"):
        stats={}
        for i,k in enumerate(("hit1","hit3","mrr3")):
            sub=lambda r:r["m"]["mix_fifo"][i]-r["m"][base][i]
            ds=np.array([sum(sub(r) for r in b) for b in buckets])
            flat=[sub(r) for r in rows]
            boot=ds[indices].sum(axis=1)/denominator
            stats[k]=dict(delta=float(ds.sum()/sizes.sum()),ci95=np.quantile(boot,[.025,.975]).tolist(),
                  wins=sum(v>0 for v in flat),losses=sum(v<0 for v in flat),ties=sum(v==0 for v in flat),
                  positive_repos=int((ds>0).sum()),negative_repos=int((ds<0).sum()),equal_repos=int((ds==0).sum()))
        output[base]=stats
    return output
def score(base,verify):
    sys.path[:0]=[str(SOTA/"prior_files"),str(SOTA/"vibe_memory"),str(base/"scripts")]
    from policy import valid
    # Deliberately separate process and projection from predict.py.
    data=pl.scan_parquet(base/"benchmark/test.parquet").select("instance_id","repo","patch").collect()
    labels={};names={}
    def anon(path):
        hh=digest(path.encode())[:16];s=names.setdefault(hh,path);assert s==path
        return hh
    for iid,repo,patch in data.iter_rows():
        paths=set()
        for line in patch.splitlines():
            if line.startswith("--- "):
                key=line[4:].split("\t")[0].removeprefix("a/")
                if valid(key):paths.add(anon(key))
        labels[iid]=(repo,paths)
    assert len(labels)==111 and sum(len(g) for _,g in labels.values())==173
    controls=json.loads((HERE.parent/"fusion"/"predictions.json").read_bytes())
    control={r["id"]:[anon(p) for p in r["arms"]["fill"]] for r in controls}
    pred=load("predictions.json.gz")
    assert set(labels)==set(control)=={r["id"] for r in pred["rows"]}
    assert pred["arms"]==list(ARMS)
    out=[];observed=[]
    for r in pred["rows"]:
        iid=r["id"];repo,gold=labels[iid];assert repo==r["repo"]
        pool=set(r["pool"]);assert len(pool)==len(r["pool"]);m={}
        arms={**r["arms"],"four_card_fill":control[iid]}
        for name,ranking in arms.items():
            assert len(ranking)==len(set(ranking))<=3
            if name in ARMS:
                assert set(ranking)<=pool
                assert len(ranking)==(min(3,len(pool)) if r["status"]=="ok" else 0)
            hit=next((i for i,v in enumerate(ranking,1) if v in gold),0)
            m[name]=[int(hit==1),int(hit>0),1/hit if hit else 0,len(gold&set(ranking)),len(ranking)]
        assert arms["frequency"][:1]==arms["mix_fifo"][:1]==arms["mix_recent"][:1]
        a=arms["frequency"];b=arms["mix_fifo"]
        observed.append(dict(id=iid,gold=sorted(gold)))
        out.append(dict(id=iid,repo=repo,m=m,known=len(pool&gold),gold_n=len(gold),status=r["status"],
                        matched=r["status"]=="ok" and bool(arms["four_card_fill"]),pool_size=len(pool),
                        diff_set=set(a)!=set(b),diff_order=a!=b))
    write("observed.json.gz",observed,verify);write("per-task.json.gz",out,verify)
    selected=[r for r in out if r["matched"]];main=panel(out)
    assert main["arms"]["four_card_fill"]["hit3"]==64
    cost={}
    for arm in ARMS:
        cost[arm]=np.array([v["cost"][arm] for v in pred["rows"]]).sum(axis=0).tolist()
    files=("PROTOCOL_RU.md","predict.py","predictions.json.gz","history-ledger.json.gz","storage.json.gz","observed.json.gz","per-task.json.gz")
    result=dict(itt=main,paired=contrasts(out),matched_with_fill=panel(selected),matched_fill_contrast=contrasts(selected)["four_card_fill"],
                seed=74037,replicates=20000,unit="repo",query_cost=cost,path_candidates=sum(v["pool_size"] for v in out if v["status"]=="ok"),
                status=dict(Counter(v["status"] for v in out)),sha256={p:digest((HERE/p).read_bytes()) for p in files})
    return result
if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--base",type=Path,default=BASE)
    cli.add_argument("--verify",action="store_true");args=cli.parse_args()
    res=score(args.base,args.verify);raw=(json.dumps(res,sort_keys=True,indent=2)+"\n").encode();path=HERE/"results.json"
    if args.verify:assert path.read_bytes()==raw
    else:path.write_bytes(raw)
    print(json.dumps({k:res[k] for k in ("itt","paired","matched_with_fill","matched_fill_contrast","query_cost")},indent=2))
