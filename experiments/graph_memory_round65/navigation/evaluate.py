"""Replay and validate ranks from sealed, target-free lists and independently supplied labels."""
import gzip
import hashlib
import json
import random
from collections import Counter
from pathlib import Path
from catalog import HERE, packed,digest
from ranking import RULES, orders

METRICS = ("hit1","hit3","hit5","mrr")
SEED = 650641


def identity(r):
    return r["session"],r["episode"],r["step"]


def position(order, gold):
    return next((i for i,p in enumerate(order,1) if p==gold),0)


def position_after_insert(base, picks, target, positions):
    place = positions.get(target)
    if place is None or place==1:
        return place or 0
    if target in picks:
        return 2+picks.index(target)
    return place+len(picks)-sum(positions[v]<place for v in picks)


def measures(rank):
    return (int(rank==1),int(0<rank<=3),int(0<rank<=5),1/rank if rank else 0)


def summarize(rows, repos):
    vals={repo:{rule:[0.,0.,0.,0.] for rule in RULES} for repo in repos}
    ns=Counter(r["repo"] for r in rows)
    for r in rows:
        for i,k in enumerate(RULES):
            rr=measures(r["ranks"][i])
            for j,v in enumerate(rr):
                vals[r["repo"]][k][j]+=v
    n=len(rows)
    totals={k:[sum(vals[r][k][j] for r in repos) for j in range(len(METRICS))] for k in RULES}
    by_repo={r:dict(n=ns[r],totals={k:dict(zip(METRICS,vs)) for k,vs in vals[r].items()}) for r in repos}
    means={k:{m:val/n if n else None for m,val in zip(METRICS,vector)} for k,vector in totals.items()}
    rng=random.Random(SEED)
    draws=[]
    for _ in range(10000):
        counts=Counter(rng.choices(repos,k=len(repos)))
        sz=sum(ns[r]*c for r,c in counts.items())
        if sz:
            draws.append((counts,sz))
    pairs=[(k,"recency_path") for k in RULES if k!="recency_path"]+[("imports","placebo")]
    deltas={}
    for k,b in pairs:
        vs={}
        for i,m in enumerate(METRICS):
            diffs={r:vals[r][k][i]-vals[r][b][i] for r in repos}
            boots=sorted(sum(diffs[r]*c for r,c in counts.items())/sz for counts,sz in draws)
            def percentile(p):
                x=p*(len(boots)-1)
                j=int(x)
                return boots[j]+(x-j)*(boots[min(j+1,len(boots)-1)]-boots[j])
            vs[m]=dict(delta=(totals[k][i]-totals[b][i])/n if n else None,
                       ci95=[percentile(.025),percentile(.975)] if boots else None)
        deltas[k+"_minus_"+b]=vs
    return dict(n=n,means=means,by_repo=by_repo,paired_deltas=deltas,valid_draws=len(draws),
                coverage={k:sum(r[k] for r in rows) for k in ("catalog_ok","anchor_in_catalog","target_in_catalog","target_in_pool","any_edge","target_edge","any_new_edge","actual_inserts","actual_top3_changed","placebo_top3_changed","slots","placebo_slots","target_selected")})


def main():
    seal=json.loads((HERE/"prediction_seal.json").read_bytes())
    p=HERE/"predictions.jsonl.gz"
    assert digest(p.read_bytes())==seal["predictions_file_sha256"]
    labels={identity(r):r for r in json.loads(gzip.decompress((HERE/"labels.json.gz").read_bytes()))}
    material=hashlib.sha256()
    rows=[]
    for line in gzip.open(p,"rb"):
        q=json.loads(line)
        gold=labels.pop(identity(q))
        y=gold["next_read"]
        ranked=orders(q)
        material.update(json.dumps([q["session"],q["episode"],q["step"],ranked],separators=(",",":"),sort_keys=True).encode()+b"\n")
        ranks=[position(order,y) for order in ranked]
        base=ranked[2]
        positions={p:i for i,p in enumerate(base,1)}
        seen=set(q["seen"])
        edges=set(q["edges"])
        eligible=[p for p in q["edges"] if p not in seen and positions[p]!=1]
        picks=sorted(eligible,key=positions.__getitem__)[:2]
        # Independent arithmetic check of the target rank after an insertion.
        assert ranks[3]==position_after_insert(base,picks,y,positions)
        assert ranks[4]==position_after_insert(base,q["placebo"],y,positions)
        assert ranks[2]!=1 or ranks[3]==1
        assert y!=q["anchor"]
        if q["catalog_ok"]:
            assert gold["novel"]==(y not in seen)
        new_edges=edges-seen
        rows.append(dict(session=q["session"],repo=q["repo"],episode=q["episode"],step=q["step"],novel=gold["novel"],
                         catalog_ok=q["catalog_ok"],anchor_in_catalog=q["anchor_in_catalog"],
                         target_in_catalog=q["catalog_ok"] and y<q["catalog_size"],target_in_pool=bool(positions.get(y)),
                         any_edge=bool(edges),target_edge=y in edges,any_new_edge=bool(new_edges),
                         actual_inserts=bool(picks),actual_top3_changed=ranked[3][:3]!=base[:3],
                         placebo_top3_changed=ranked[4][:3]!=base[:3],slots=len(picks),placebo_slots=len(q["placebo"]),
                         target_selected=y in picks,ranks=ranks))
    assert not labels and material.hexdigest()==seal["ranking_arrays_sha256"]
    repos=sorted(set(r["repo"] for r in rows))
    scopes=dict(all=rows,novel=[r for r in rows if r["novel"]],repeat=[r for r in rows if not r["novel"]])
    result=dict(rules=RULES,seed=SEED,bootstraps=10000,queries=len(rows),sessions=len({r["session"] for r in rows}),repositories=len(repos),
                scopes={scope:summarize(qq,repos) for scope,qq in scopes.items()})
    (HERE/"ranks.json.gz").write_bytes(packed(rows))
    (HERE/"results.json").write_text(json.dumps(result,sort_keys=True,indent=2)+"\n",encoding="utf8")
    print("Validated ranks and repository bootstrap",len(rows),material.hexdigest())


if __name__=="__main__":
    main()
