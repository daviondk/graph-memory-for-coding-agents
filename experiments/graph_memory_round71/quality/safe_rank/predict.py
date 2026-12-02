"""Frozen adjacent-swap study; read only archived rankings and ungraded R71 graph scores."""
import sys
from pathlib import Path
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from common import HERE, OLD, read, save, sha

OUT=HERE/"safe_rank"
METHODS=("linked","rewired")


def position(doc, order):
    return order.index(doc)+1 if doc in order[:10] else 11


def main():
    old={x["task"]:x for x in read(OLD/"inputs.json.gz")}
    seal=read(HERE/"prediction-seal.json")
    assert sha((HERE/"predictions.json.gz").read_bytes())==seal["predictions.json.gz"]
    assert sha((OLD/"inputs.json.gz").read_bytes())==read(HERE/"inputs.json")["sources"]["inputs.json.gz"]
    rows=[]
    for src in read(HERE/"predictions.json.gz"):
        t=src["target"]
        carrier=src["arms"]["qwen" if src["panel"]=="lite" else "fusion"]
        a,b=carrier[:2]
        comparators=[old[t]["ranks"][m] for m in ("bm25_outcome","dense_flat")]
        witness=[position(b,k)<position(a,k) for k in comparators]
        rank_two={}
        for m in METHODS:
            s={d:row[m] for d,row in src["scores"].items()}
            rank_two[m]=s[b]>max(s[d] for d in carrier[:5] if d!=b)
        rows.append(dict(target=t,repo=src["repo"],panel=src["panel"],carrier=carrier,corroboration=witness,
                         rank_two=rank_two,eligible={m:rank_two[m] and any(witness) for m in METHODS}))
    for panel in ("lite","extension"):
        subset=[r for r in rows if r["panel"]==panel]
        eligible={m:sorted([r["target"] for r in subset if r["eligible"][m]],key=lambda t:sha(("R71-safe|"+t).encode())) for m in METHODS}
        b=min(map(len,eligible.values()))
        for r in subset:
            init=r["carrier"]
            swap=[init[1],init[0],*init[2:]]
            arms={"carrier":init}
            for m in METHODS:
                arms[m]=swap if r["eligible"][m] else init
                arms[m+"_budget"]=swap if r["target"] in eligible[m][:b] else init
            r["arms"]=arms
    save(OUT/"predictions.json.gz",rows)
    save(OUT/"seal.json",{n:sha((OUT/n).read_bytes()) for n in ("PROTOCOL_RU.md","predict.py","predictions.json.gz")})


if __name__=="__main__":
    main()
