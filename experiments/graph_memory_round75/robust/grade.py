"""Grade sealed recommendations against historically observed or official target changes."""
from collections import defaultdict
import gzip
import json
from pathlib import Path
import sys
import numpy as np

HERE = Path(__file__).resolve().parent
R74 = HERE.parents[1]/"graph_memory_round74"


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def metrics(paths,gold):
    rank=next((i for i,p in enumerate(paths,1) if p in gold),0)
    return (int(rank==1),int(rank>0),1/rank if rank else 0)


def panel(name,rows):
    if name=="official":
        gold={r["id"]:set(r["gold"]) for r in load(R74/"official/observed.json.gz")}
        full={r["id"]:r["arms"]["archive"] for r in load(R74/"official/predictions.json.gz")["rows"]}
    else:
        gold={iid:set(paths) for iid,paths,_ in load(R74/"holdout/feedback.json.gz") if paths}
        full={r[1]:r[4][2] for r in load(R74/"holdout/predictions.json.gz")["rows"]}
    valid=[r for r in rows if r["id"] in gold]
    assert len(valid)==len(gold)==(111 if name=="official" else 476)
    groups=defaultdict(list)
    totals={arm:[0,0,0.0] for arm in ("base","stable","archive")}
    changed_order=changed_set=worlds=win=loss=0
    overlaps={"base":[],"stable":[]}
    differences=[]
    for r in valid:
        iid=r["id"]
        changed_order+=r["stable"]!=r["base"]
        changed_set+=set(r["stable"])!=set(r["base"])
        worlds+=r["n_worlds"]
        for arm in overlaps:
            overlaps[arm].append(r[arm+"_mass"]/r["n_worlds"])
        scores={}
        for arm in totals:
            scores[arm]=metrics(full[iid] if arm=="archive" else r[arm],gold[iid])
            for i,v in enumerate(scores[arm]):
                totals[arm][i]+=v
        diff=scores["stable"][1]-scores["base"][1]
        groups[r["repo"]].append(diff)
        win+=diff>0
        loss+=diff<0
        if r["stable"]!=r["base"]:
            differences.append({"id":iid,"base":r["base"],"stable":r["stable"],"metrics":scores})
    buckets=[groups[k] for k in sorted(groups)]
    rng=np.random.default_rng(75507)
    draws=rng.integers(len(buckets),size=(20000,len(buckets)))
    densities=np.asarray([sum(b) for b in buckets])[draws].sum(axis=1)/np.asarray([len(b) for b in buckets])[draws].sum(axis=1)
    return {"n":len(valid),"repositories":len(groups),"worlds":worlds,"changed_order":changed_order,
            "changed_set":changed_set,"scores":{a:{"hit1":v[0],"hit3":v[1],"mrr3":v[2]/len(valid)} for a,v in totals.items()},
            "gains":win,"losses":loss,"ties":len(valid)-win-loss,"hit3_difference":(win-loss)/len(valid),
            "ci95":np.quantile(densities,[.025,.975]).tolist(),
            "overlap_per_target":{k:sum(v)/len(v) for k,v in overlaps.items()},"changed":differences}


if __name__=="__main__":
    result={name:panel(name,rows) for name,rows in load(HERE/"predictions.json.gz").items()}
    text=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"results.json"
    if "--verify" in sys.argv:
        assert file.read_bytes()==text
    else:
        file.write_bytes(text)
    for name,p in result.items():
        print(name,{k:v for k,v in p.items() if k!="changed"})
