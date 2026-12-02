"""Grade all frozen swaps. Recompute the decision independently, including equal-budget allocation."""
import hashlib
import sys
from pathlib import Path
from statistics import mean
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from common import HERE, OLD, read, save, sha
from grade import paired

OUT=HERE/"safe_rank"


def main():
    seal=read(OUT/"seal.json")
    assert all(sha((OUT/name).read_bytes())==digest for name,digest in seal.items())
    records=read(OUT/"predictions.json.gz")
    parents={r["target"]:r for r in read(HERE/"predictions.json.gz")}
    archives={r["task"]:r["ranks"] for r in read(OLD/"inputs.json.gz")}
    labels=read(HERE/"labels.json.gz")["targets"]
    results={}
    outcomes={}
    for panel in ("lite","extension"):
        rows=[r for r in records if r["panel"]==panel]
        eligible={"linked":[],"rewired":[]}
        for r in rows:
            t=r["target"]
            prior=parents[t]
            base=prior["arms"]["qwen" if panel=="lite" else "fusion"]
            heads=base[:2]
            assert base==r["carrier"]
            pv=[]
            for score in ("bm25_outcome","dense_flat"):
                places=dict(zip(archives[t][score][:10],range(1,11)))
                pv.append(places.get(heads[1],11)<places.get(heads[0],11))
            assert pv==r["corroboration"]
            for method in eligible:
                scores=prior["scores"]
                peak=max(x[method] for x in scores.values())
                wins=[d for d,s in scores.items() if s[method]==peak and peak>0]
                second=wins==heads[1:]
                qualifies=second and any(pv)
                assert second==r["rank_two"][method] and qualifies==r["eligible"][method]
                if qualifies:
                    eligible[method].append(t)
        budget=min(len(eligible[m]) for m in eligible)
        sets={m:set(sorted(ts,key=lambda t:hashlib.sha256(b"R71-safe|"+t.encode()).digest())[:budget]) for m,ts in eligible.items()}
        for r in rows:
            t=r["target"]
            base=r["carrier"]
            outcomes[t]={}
            for m,order in r["arms"].items():
                crossed=order[0]!=base[0]
                assert max(abs(base.index(doc)-j) for j,doc in enumerate(order))<=1
                assert order[2:]==base[2:]
                if m!="carrier":
                    kind=m.split("_")[0]
                    assert crossed==(t in (sets[kind] if m.endswith("_budget") else eligible[kind]))
                outcomes[t][m]=min((j for j,doc in enumerate(order,1) if doc in labels[t]["positive"]),default=0)
        repos=[r["repo"] for r in rows]
        arms={}
        for m in rows[0]["arms"]:
            places=[outcomes[r["target"]][m] for r in rows]
            arms[m]=dict(hit1=places.count(1),hit3=sum(0<i<=3 for i in places),hit5=sum(0<i<=5 for i in places),
                         mrr10=mean(1/i if i else 0 for i in places),changed=sum(r["carrier"]!=r["arms"][m] for r in rows))
        comparisons={}
        for a,b in (("linked","carrier"),("rewired","carrier"),("linked","rewired"),
                    ("linked_budget","rewired_budget"),("linked_budget","carrier"),("rewired_budget","carrier")):
            d=[int(outcomes[r["target"]][a]==1)-int(outcomes[r["target"]][b]==1) for r in rows]
            comparisons[a+"-"+b]=paired(d,repos)
        results[panel]=dict(n=len(rows),repos=len(set(repos)),quota=budget,arms=arms,comparisons=comparisons,
                            corroboration=sum(any(r["corroboration"]) for r in rows),
                            rank_two={m:sum(r["rank_two"][m] for r in rows) for m in eligible},
                            total_possible_rescues_top2=sum(outcomes[r["target"]]["carrier"]==2 for r in rows),
                            total_possible_rescues_top5=sum(1<outcomes[r["target"]]["carrier"]<=5 for r in rows),
                            equal_budget_trigger_overlap=len(sets["linked"]&sets["rewired"]))
    save(OUT/"results.json",results)
    save(OUT/"per-target.json.gz",outcomes)
    save(OUT/"audit.json",dict(reconstructed_rankings=sum(len(v) for v in outcomes.values()),hashes={n:sha((OUT/n).read_bytes()) for n in ("results.json","per-target.json.gz")}))
    for p,r in results.items():
        print(p, {k:v for k,v in r.items() if k not in ("comparisons","arms")},r["arms"],r["comparisons"]["linked-carrier"],r["comparisons"]["linked_budget-rewired_budget"])


if __name__=="__main__":
    main()
