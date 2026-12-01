"""Join frozen forecasts to successful observed file switches and independently audit path ranks."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import json
import random
from statistics import mean

from freeze import CACHE, HERE, digest, packed, read
from policy import after, variants

NAMES=("base","imports","search","combined","placebo","stale_search","stale_combined")
CONTRASTS=("search","placebo","stale_search","stale_combined","imports","base")
SEED=65078


def grade(projections):
    states=read(HERE/"states.json.gz")
    forecasts=read(HERE/"forecasts.json.gz")
    receipts=read(HERE/"receipts.json.gz")
    rows=[]
    for key,source in sorted(projections.items()):
        issue,actor=key.split("/")
        seen=set()
        current=None
        for step,command,target in source:
            if current is not None and command=="open":
                source_step,search,stale=forecasts[key][str(step)]
                assert source_step==current and source_step<step
                order,k,imports,fake,n_seen=states[key][str(source_step)]
                assert target!=anchor
                assert len(seen)-1==n_seen and set(order[:n_seen])==seen-{anchor}
                r={"imports":imports,"fake":fake,"search":search}
                fv=variants(r)
                sv=variants(dict(r,search=stale))
                inserts={n:fv[n] for n in NAMES[:5]}
                inserts.update(stale_search=sv["search"],stale_combined=sv["combined"])
                base=order.index(target)+1 if target in order else 0
                rank={}
                top3={}
                for name,picks in inserts.items():
                    assert len(picks)<=2 and len(set(picks))==len(picks) and all(k<p<=len(order) for p in picks)
                    value=after(base,k,picks)
                    selected=[order[p-1] for p in picks]
                    full=order[:k]+selected+[v for v in order[k:] if v not in selected]
                    assert value==(full.index(target)+1 if target in full else 0)
                    assert full[:n_seen]==order[:n_seen] and len(full)==len(order)==len(set(full))
                    rank[name]=value
                    top3[name]=full[:3]
                if target in seen:
                    assert len(set(rank.values()))==1
                rows.append(dict(issue=issue,actor=actor,repo=receipts[key]["repo"],step=step,source_step=source_step,
                    novel=target not in seen,outside=base==0,pool=len(order),keep=k,real=len(imports),fake=len(fake),fresh=len(search),stale=len(stale),
                    conflict=bool(imports and search and imports[0]!=search[0]),ranks=rank,
                    top3_diff={cmp:top3["combined"]!=top3[cmp] for cmp in CONTRASTS}))
            seen.add(target)
            current,anchor=step,target
    return rows


def summary(rows):
    if not rows:
        return {"n":0}
    out={}
    for name in NAMES:
        ranks=[r["ranks"][name] for r in rows]
        out[name] = {f"hit{k}":sum(0<x<=k for x in ranks) for k in (1,3,5)}
        out[name]["mrr"]=mean(1/x if x else 0 for x in ranks)
    return dict(n=len(rows),not_in_pool=sum(r["outside"] for r in rows),
                not_in_pool_fraction=mean(r["outside"] for r in rows),metrics=out,
                changed_top3={name:sum(r["top3_diff"][name] for r in rows) for name in CONTRASTS})


@lru_cache(maxsize=2)
def resamples(n):
    rng=random.Random(SEED)
    return [rng.choices(range(n),k=n) for _ in range(10000)]


def effect(rows,other,cluster):
    groups=defaultdict(list)
    for r in rows:
        a,b=r["ranks"]["combined"],r["ranks"][other]
        groups[r[cluster]].append(int(0<a<=3)-int(0<b<=3))
    keys=sorted(groups)
    dx=[sum(groups[k]) for k in keys]
    ns=[len(groups[k]) for k in keys]
    tot=sum(dx)
    total=sum(ns)
    boots=sorted(sum(dx[i] for i in take)/sum(ns[i] for i in take) for take in resamples(len(keys)))
    def quant(q):
        ix=q*(len(boots)-1)
        lo=int(ix)
        return boots[lo]+(ix-lo)*(boots[min(lo+1,len(boots)-1)]-boots[lo])
    wins=sum(r.count(1) for r in groups.values())
    losses=sum(r.count(-1) for r in groups.values())
    loo=[(tot-d)/(total-n) for d,n in zip(dx,ns) if total>n]
    return dict(delta=tot/total,wins=wins,losses=losses,ties=total-wins-losses,ci95=[quant(.025),quant(.975)],
        equal_cluster=mean(mean(v) for v in groups.values()),loo=[min(loo),max(loo)] if loo else None,
        counts_by_cluster={k:[sum(groups[k]),len(groups[k])] for k in keys})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    seal=read(HERE/"prediction_seal.json")
    for f in ("states.json.gz","forecasts.json.gz","receipts.json.gz"):
        assert digest((HERE/f).read_bytes())==seal[f]
    assert digest((HERE/"cohort.json").read_bytes())==seal["cohort_sha256"]
    name="observed.json.gz"
    input_path=HERE/name if (HERE/name).exists() else CACHE/name
    observations=input_path.read_bytes()
    assert digest(observations)==seal[name]
    rows=grade(read(input_path))
    roster=read(HERE/"cohort.json")["tasks"]
    receipts=read(HERE/"receipts.json.gz")
    subgroups={"all":rows,"novel":[r for r in rows if r["novel"]],"repeat":[r for r in rows if not r["novel"]],
        "conflict":[r for r in rows if r["conflict"]],"no_conflict":[r for r in rows if not r["conflict"]]}
    for actor in sorted({m for t in roster.values() for m in t["models"]}):
        subgroups[actor]=[r for r in rows if r["actor"]==actor]
    for repo in sorted({t["repo"] for t in roster.values()}):
        subgroups[repo]=[r for r in rows if r["repo"]==repo]
    for a in range(2):
        for b in range(2):
            subgroups[f"import{a}_search{b}"]=[r for r in rows if bool(r["real"])==bool(a) and bool(r["fresh"])==bool(b)]
    all_traces=set(receipts);used={(r["issue"]+"/"+r["actor"]) for r in rows}
    states=read(HERE/"states.json.gz")
    forecasts=read(HERE/"forecasts.json.gz")
    eligible={k:sorted(map(int,v)) for k,v in states.items() if v}
    for k,steps in eligible.items():
        assert sorted(map(int,forecasts[k]))==list(range(steps[0]+1,receipts[k]["steps"]))
    terminal={k:receipts[k]["steps"]-steps[-1]-1 for k,steps in eligible.items()}
    completeness=dict(raw_steps=sum(v.get("steps",0) for v in receipts.values()),traces_with_windows=len(eligible),
        forecasts=sum(len(x) for x in forecasts.values()),terminal_forecasts=sum(terminal.values()),
        traces_with_terminal_forecasts=sum(v>0 for v in terminal.values()))
    assert used<=all_traces
    result=dict(completeness=completeness,scopes={k:summary(v) for k,v in subgroups.items()},
        actors_without_targets=sorted(all_traces-used),issues_without_targets=sorted(set(roster)-{r["issue"] for r in rows}),
        total_issues=len(roster),issues_with_targets=len({r["issue"] for r in rows}),actors_with_targets=len(used),
        valid_windows=sum(r.get("valid_windows",0) for r in receipts.values()),
        clusters={cluster:{c:effect(rows,c,cluster) for c in CONTRASTS} for cluster in ("repo","issue")})
    blobs={"ranks.json.gz":packed(rows),"results.json":(json.dumps(result,sort_keys=True,indent=2)+"\n").encode(),name:observations}
    for key,blob in blobs.items():
        path=HERE/key
        if args.verify:
            assert path.read_bytes()==blob,key
        else:
            path.write_bytes(blob)
    print("Targets",len(rows),"issues",result["issues_with_targets"],"actors",len(used),"metrics",result["scopes"]["all"])
    print("Primary",result["clusters"]["repo"]["search"])

if __name__=="__main__":
    main()
