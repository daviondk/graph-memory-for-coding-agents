"""Replay a budgeted reader from sealed proposals, physical costs and official labels."""
from fractions import Fraction
import gzip
import json
from pathlib import Path
import sys
import numpy as np

HERE=Path(__file__).resolve().parent
BIND=HERE.parent/"binding"
sys.path.insert(0,str(BIND))
from cards import archive


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def evaluate():
    panel=read(HERE/"predictions.json.gz")
    decisions=read(BIND/"decisions.json.gz")
    calls=read(BIND/"calls.json.gz")
    gold={r["id"]:set(r["gold"]) for r in read(HERE.parents[1]/"graph_memory_round74/official/observed.json.gz")}
    frozen=json.loads((BIND/"results.json").read_bytes())
    size=sum(r["n"]>1 for r in panel)
    repos=sorted({r["repo"] for r in panel})
    idx=[repos.index(r["repo"]) for r in panel]
    rng=np.random.default_rng(76157)
    draws=rng.integers(len(repos),size=(20000,len(repos)))
    denominators=np.bincount(idx)[draws].sum(axis=1)
    summary={}
    rows=[]
    for layout in ("A","B"):
        def compute(r,mode):
            iid=r["id"]
            model=decisions[iid][layout]["names"]
            call=model["call"]
            paid=False
            if mode=="gate":
                paid=r["n"]>1 and Fraction(*r["margin"])==1
            elif mode.startswith(("margin_", "hash_")):
                order,budget=mode.split("_")
                paid=r.get(order+"_order",size)<size*int(budget)//100
            elif mode=="model":paid=r["n"]>1
            selected=model["file"] if paid else r["graph" if mode=="graph" else "lexical"]
            return dict(id=iid,ok=int(selected in gold[iid]),call=int(paid),
                        tokens=calls[call]["n_input"] if paid else 0,
                        wins=int(selected in gold[iid] and model["file"] not in gold[iid]),
                        losses=int(selected not in gold[iid] and model["file"] in gold[iid]),
                        same=int(selected==model["file"]))
        block={}
        for mode in ("lexical","graph","gate","model",*(f"{order}_{k}" for k in (0,25,50,75,100) for order in ("margin","hash"))):
            values=[compute(r,mode) for r in panel]
            diff=np.array([v["wins"]-v["losses"] for v in values])
            sums=np.bincount(idx,weights=diff,minlength=len(repos))
            block[mode]={k:sum(v[k] for v in values) for k in ("ok","call","tokens","wins","losses","same")}
            block[mode]["ci95_vs_model"]=np.quantile(sums[draws].sum(axis=1)/denominators,[.025,.975]).tolist()
            rows.append(dict(layout=layout,mode=mode,answers=values))
        assert block["model"]["ok"]==frozen["hit1"][layout+"_names"]
        for order in ("hash","margin"):
            assert block[order+"_100"]==block["model"] and block[order+"_0"]==block["lexical"]
        block["oracle_hits"]=block["model"]["ok"]+block["lexical"]["wins"]
        summary[layout]=block
    return rows, summary


if __name__=="__main__":
    rows,summary=evaluate()
    verify="--verify" in sys.argv
    archive(HERE/"per-task.json.gz",rows,verify)
    raw=(json.dumps(summary,indent=2,sort_keys=True)+"\n").encode()
    if verify: assert (HERE/"results.json").read_bytes()==raw
    else: (HERE/"results.json").write_bytes(raw)
    for lay,block in summary.items():
        print(lay,{k:(v["ok"],v["call"],v["tokens"]) if isinstance(v,dict) else v for k,v in block.items()})
