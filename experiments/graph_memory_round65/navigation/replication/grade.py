"""Grade sealed import forecasts. Paired CIs resample repositories or entire tasks with both actors."""
import gzip
import hashlib
import json
import random
from collections import Counter
from pathlib import Path
from freeze import HERE,RULES,rank_arrays,canon
from catalog import digest,packed
from trees import cohort
from evaluate import measures,METRICS,position

SEED=650641
PRIMARY=RULES.index("all_protected")
COMPARATORS=("recency_path","protected_placebo","one_protected")
def key(r):
    return r["issue"],r["actor"],r["source_step"]

def totals(rows):
    out={m:[0.,0.,0.,0.] for m in RULES}
    for r in rows:
        for i,m in enumerate(RULES):
            for j,v in enumerate(measures(r["ranks"][i])):
                out[m][j]+=v
    return out


def ci_for(rows,groups,field):
    per={g:[] for g in groups}
    for r in rows:
        per[r[field]].append(r)
    sums={g:totals(sub) for g,sub in per.items()}
    draw=[]
    gen=random.Random(SEED)
    for _ in range(10000):
        w=Counter(gen.choices(groups,k=len(groups)))
        denom=sum(k*len(per[g]) for g,k in w.items())
        if denom:
            draw.append((w,denom))
    estimates={}
    for b in COMPARATORS:
        estimates[b]={}
        other=RULES.index(b)
        for j,m in enumerate(METRICS):
            diffs={g:sums[g]["all_protected"][j]-sums[g][b][j] for g in groups}
            if not any(diffs.values()):
                lo,hi=0.,0.
            else:
                bs=sorted(sum(w*diffs[g] for g,w in weights.items())/den for weights,den in draw)
                def pct(p):
                    x=(len(bs)-1)*p;i=int(x)
                    return bs[i]+(x-i)*(bs[min(i+1,len(bs)-1)]-bs[i])
                lo,hi=pct(.025),pct(.975)
            signs=[(measures(r["ranks"][PRIMARY])[j],measures(r["ranks"][other])[j]) for r in rows]
            estimates[b][m]=dict(delta=sum(diffs.values())/len(rows),ci95=[lo,hi],wins=sum(x>y for x,y in signs),losses=sum(x<y for x,y in signs))
    return dict(valid_bootstraps=len(draw),compared_to=estimates)


def scope(rows,repos,tasks,with_ci):
    n=len(rows)
    rr=totals(rows)
    out={"n":n,"sessions":len({(r["issue"],r["actor"]) for r in rows}), "tasks":len({r["issue"] for r in rows}),"repos":len({r["repo"] for r in rows}),
         "means":{m:{k:vs[i]/n if n else None for i,k in enumerate(METRICS)} for m,vs in rr.items()},
         "totals":{m:dict(zip(METRICS,vs)) for m,vs in rr.items()},
         "coverage":{k:sum(r[k] for r in rows) for k in ("catalog_ok","anchor_in_catalog","target_in_catalog","target_in_pool","any_edges","any_novel_edges","target_edge","target_selected","opened_new_slots","top3_changed","top3_insert_possible","actual_import_in_3","seen_positions")}}
    if n and with_ci:
        out["repo_bootstrap"]=ci_for(rows,repos,"repo")
        out["task_bootstrap"]=ci_for(rows,tasks,"issue")
    return out


def main():
    seal=json.loads((HERE/"prediction_seal.json").read_bytes())
    p=HERE/"predictions.jsonl.gz"
    assert digest(p.read_bytes())==seal["predictions_sha256"]
    labels={key(r):r for r in json.load(gzip.open(HERE/"labels.json.gz","rt"))}
    material=hashlib.sha256();rows=[]
    for line in gzip.open(p,"rb"):
        q=json.loads(line);z=labels.pop(key(q));y=z["target"]
        ranked=rank_arrays(q);base=ranked[2];rr=[position(a,y) for a in ranked]
        material.update(canon([q["issue"],q["actor"],q["source_step"],ranked])+b"\n")
        seen=set(q["seen"]);edges=set(q["edges"])
        selected=[c for c in base if c in edges-seen-set(base[:1])][:2]
        s=min(len(base),max(1,len(seen)))
        assert all(ranked[i][:len(seen)]==q["seen"] for i in [2,4,5])
        if q["catalog_ok"]:
            assert z["novel"]==(y not in seen)
        if not z["novel"]:
            assert rr[2]==rr[4]==rr[5]
        rows.append(dict(issue=q["issue"],repo=q["repo"],actor=q["actor"],source_step=q["source_step"],target_step=z["target_step"],target_kind=z["target_kind"],
                         novel=z["novel"],ranks=rr,catalog_ok=q["catalog_ok"],anchor_in_catalog=q["anchor_in_catalog"],
                         target_in_catalog=q["catalog_ok"] and y<q["catalog_size"],target_in_pool=rr[2]>0,any_edges=bool(edges),any_novel_edges=bool(edges-seen),
                         target_edge=y in edges,target_selected=y in selected,opened_new_slots=bool(selected),top3_changed=ranked[4][:3]!=base[:3],
                         top3_insert_possible=s<3 and bool(selected),actual_import_in_3=bool(set(ranked[4][:3])&set(selected)),seen_positions=len(seen)))
    assert not labels and material.hexdigest()==seal["ranking_arrays_sha256"]
    roster=cohort();repos=sorted({v["repo"] for v in roster.values()});tasks=sorted(roster)
    scopes={"all":rows,"novel":[r for r in rows if r["novel"]],"repeat":[r for r in rows if not r["novel"]],
            "explicit_open":[r for r in rows if r["target_kind"]=="open"]}
    for actor in sorted({r["actor"] for r in rows}):
        scopes[actor]=[r for r in rows if r["actor"]==actor]
    prev=json.load(gzip.open(HERE.parents[1]/"transfer/transfer-trials.json.gz","rt"))
    theirs={(r["issue"],r["actor"],r["step"]):r["novel"] for r in prev}
    ours={(r["issue"],r["actor"],r["target_step"]):r["novel"] for r in rows}
    keys=set(theirs)&set(ours)
    assert all(ours[k]==theirs[k] for k in keys)
    result=dict(rules=RULES,seed=SEED,bootstrap=10000,source_issues=len(tasks),source_repos=len(repos),source_models=2,
                matched_transfer=dict(matched=len(keys),current_only=len(ours.keys()-theirs.keys()),previous_only=len(theirs.keys()-ours.keys()),
                                      novel_status_matches=len(keys),explicit_open=len(scopes["explicit_open"])),
                scopes={},by_repo={repo:scope([r for r in rows if r["repo"]==repo],repos,tasks,False) for repo in repos})
    for name,sub in scopes.items():
        if name=="explicit_open" and len(sub)==len(rows):
            result["scopes"][name]=dict(same_as="all",n=len(rows))
        else:
            result["scopes"][name]=scope(sub,repos,tasks,True)
    (HERE/"ranks.json.gz").write_bytes(packed(rows))
    (HERE/"results.json").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf8")
    print("Validated",len(rows),"full ranks; matched transfer targets",len(keys))


if __name__=="__main__":
    main()
