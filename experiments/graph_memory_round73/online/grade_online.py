"""After forecast freeze, connect the observed target at each node and score the policy chosen before it."""
from collections import Counter,defaultdict
from random import Random
import sys
from select_data import HERE,store,read,sha
from forecast_online import MODES,load_panel


def pairs(rows,base):
    by=defaultdict(list)
    for r in rows:
        by[r["task"]].append((r["ranks"]["adaptive"]==1)-(r["ranks"][base]==1))
    groups=[(len(v),sum(v)) for _,v in sorted(by.items())]
    rng=Random(73041)
    boots=[]
    for _ in range(10000):
        sample=rng.choices(groups,k=len(groups))
        boots.append(sum(v for n,v in sample)/sum(n for n,v in sample))
    boots.sort()
    def quant(p):
        z=p*9999
        return boots[int(z)]+(boots[int(z)+1]-boots[int(z)])*(z-int(z))
    ds=[d for v in by.values() for d in v]
    return dict(wins=ds.count(1),losses=ds.count(-1),ties=ds.count(0),delta=sum(ds)/len(ds),
                ci=[quant(.025),quant(.975)],tasks=len(groups))


def metrics(rows):
    if not rows:return dict(n=0)
    by=defaultdict(list)
    for r in rows:by[r["task"]].append(r)
    count=Counter()
    for r in rows:
        count.update(disagreement=r["discord"],observed_credit=r["prior_N"]>0,
                     observed_same_credit=r["prior_cell"]>0,disagreement_after_credit=r["discord"] and r["prior_N"]>0,
                     disagreement_after_same_credit=r["discord"] and r["prior_cell"]>0,
                     writes=r["gain"]!=0,chosen_typed=r["choose_typed"],changed_from_promoted=r["discord"] and r["choose_typed"],
                     oracle_hits=any(r["ranks"][k]==1 for k in ("typed","promoted")),empty_slots=r["slots"]==0)
    oracle=sum(max(sum(r["ranks"][m]==1 for r in block) for m in ("typed","promoted")) for block in by.values())
    ms={}
    for m in MODES:
        ranks=[r["ranks"][m] for r in rows]
        firsts=[next((i for i,r in enumerate(block,1) if r["ranks"][m]==1),None) for block in by.values()]
        firsts=[i for i in firsts if i is not None]
        total=ranks.count(1)
        ms[m]=dict(hit1=total,hit2=sum(0<i<=2 for i in ranks),hit3=sum(i>0 for i in ranks),
                   mrr3=sum(1/i for i in ranks if i)/len(ranks),first_action_hit=sum(block[0]["ranks"][m]==1 for block in by.values()),
                   tasks_ever_hit=len(firsts),sum_actions_to_first_hit=sum(firsts),mean_actions_to_first_hit=sum(firsts)/len(firsts) if firsts else None,
                   regret_to_task_best=oracle-total)
    return dict(n=len(rows),tasks=len(by),metrics=ms,diagnostics=dict(count),task_best_total=oracle)


def main(verify):
    seal=read(HERE/"seal.json")
    assert all(sha(HERE/n)==h for n,h in seal.items())
    predictions=read(HERE/"predictions.json.gz")
    allcases={}; coverage={}
    for key,panel in predictions.items():
        trees,labels=load_panel(key)
        rows=[]
        for tree in trees:
            q=tree["id"]
            observed=labels[q]
            cases=panel[q]
            assert [r["node"] for r in cases]==[n["id"] for n in tree["nodes"]]
            for z in cases:
                pair=observed.get(str(z["node"]))
                if not pair:continue
                kind,path=pair
                v=z["kinds"][kind];a,b=v["typed"],v["promoted"]
                orders=dict(typed=a,promoted=b,adaptive=v["adaptive"])
                orders["global"]=a if v["global_typed"] else b
                orders["prior"]=a if v["prior_typed"] else b
                assert len(a)<=3 and all(set(o)==set(a) and len(o)==len(a) for o in orders.values())
                ranks={m:o.index(path)+1 if path in o else 0 for m,o in orders.items()}
                diff=(ranks["typed"]==1)-(ranks["promoted"]==1)
                rows.append(dict(task=q,node=z["node"],repo=tree["repo"],kind=kind,cell=v["cell"],
                                 ranks=ranks,gain=diff,prior_N=z["N"],prior_cell=z["prior_cell_writes"][v["cell"]],
                                 discord=a!=b,choose_typed=v["adaptive_typed"],slots=len(a)))
        allcases[key]=rows;coverage[key]=dict(trees=len(trees),nodes=sum(map(len,panel.values())))
    panels={"new":allcases["new"],"dev":allcases["dev71"]+allcases["dev61"],
            "dev71":allcases["dev71"],"dev61":allcases["dev61"]}
    results={}
    for name,p in panels.items():
        res=metrics(p)
        res.update(paired={m:pairs(p,m) for m in MODES if m!="adaptive"},discord=metrics([r for r in p if r["discord"]]),
                   informed_discord=metrics([r for r in p if r["discord"] and r["prior_N"]]),
                   cells={str(k):metrics([r for r in p if r["cell"]==k]) for k in range(4)},
                   by_repo={k:metrics([r for r in p if r["repo"]==k]) for k in sorted({r["repo"] for r in p})})
        results[name]=res
    store(HERE/"per-action.json.gz",allcases,verify)
    store(HERE/"results.json",dict(panels=results,coverage=coverage),verify)
    print({k:({m:z["hit1"] for m,z in v["metrics"].items()},v["n"],v["paired"]["promoted"],v["diagnostics"]) for k,v in results.items() if k in ("new","dev")})


if __name__=="__main__":
    main("--verify" in sys.argv)
