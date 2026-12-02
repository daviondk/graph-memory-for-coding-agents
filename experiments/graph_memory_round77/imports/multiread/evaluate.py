"""Grade the frozen K=4 policy and its one-slot controls; report diagnostic reach separately."""
from collections import defaultdict
import numpy as np
from external import HERE, OLD, selected
from shared import PANEL, read, roster, save, sig, task
MODES=("original","one","four","same_source_name")
HORIZONS=("original","one","two","four","all")


def compare(rows,control):
    if not rows:
        return None
    ids=sorted({r["task"] for r in rows})
    groups=np.array([ids.index(r["task"]) for r in rows])
    sizes=np.bincount(groups)
    draws=np.random.default_rng(77104).integers(len(ids),size=(20000,len(ids)))
    denom=sizes[draws].sum(axis=1)
    dif=np.array([int(r["ranks"]["four"]>0)-int(r["ranks"][control]>0) for r in rows])
    totals=np.bincount(groups,weights=dif)
    return dict(n=len(rows),tasks=len(ids),wins=int((dif>0).sum()),losses=int((dif<0).sum()),
                ties=int((dif==0).sum()),delta=float(dif.mean()),macro=float((totals/sizes).mean()),
                ci95=np.quantile(totals[draws].sum(axis=1)/denom,[.025,.975]).tolist())


def summary(rows):
    assert rows
    t={}
    for m in ("base",*MODES):
        ranks=[r["ranks"][m] for r in rows]
        extras=sum(v>0 and not r["ranks"]["base"] for v,r in zip(ranks,rows))
        added=sum(r["proposed"][m] for r in rows) if m!="base" else 0
        t[m]=dict(hits=sum(x>0 for x in ranks),mrr4=sum(1/x if x else 0 for x in ranks)/len(rows),
                  new_correct=extras,added=added,precision=extras/added if added else None,
                  returned_slots=sum(r["n_base"] for r in rows)+added)
    reach={}
    for h in HORIZONS:
        reach[h]=dict(sibling=sum(r["reach"][h][0] for r in rows),explicit=sum(r["reach"][h][1] for r in rows),
                      offered_pool=sum(r["pool_sizes"][h][0] for r in rows),
                      offered_imports=sum(r["pool_sizes"][h][1] for r in rows))
    return dict(n=len(rows),tasks=len({r["task"] for r in rows}),policies=t,oracle=reach,
                different_selected_source_vs_original=sum(r["source_changed"] for r in rows),
                different_selected_source_vs_one=sum(r["source_changed_one"] for r in rows),
                read_sources=sum(r["reads"] for r in rows),visited_rows=sum(r["inspected"] for r in rows),
                mean_seen=sum(r["seen"] for r in rows)/len(rows),max_seen=max(r["seen"] for r in rows))


def main():
    seal=read(HERE/"seal.json")
    for group,folder in (("local",HERE),("parent",HERE.parent),("independent",OLD)):
        assert all(sig(folder/k)==v for k,v in seal[group].items())
    orig_sig=read(HERE.parent/"seal.json")
    assert all(sig(PANEL/k)==v for k,v in orig_sig["legacy"].items())
    forecasts=read(HERE/"forecasts.json.gz")
    aliases=read(HERE.parent/"aliases.json.gz")
    aliases["independent"]=read(HERE/"external-aliases.json.gz")
    labels_raw=read(PANEL/"actions.json.gz")
    labels_raw["independent"]=read(OLD/"feedback.json.gz")
    tasks={f:[r["id"] for r in rs] for f,rs in roster().items()}
    tasks["independent"]=[r["id"] for r in selected()]
    canonical={f:{(r["task"],r["section"],r["node"]):r["ranks"]["first_import"] for r in rows}
               for f,rows in read(HERE.parent/"per-action.json.gz").items()}
    comparisons={}
    detail={}
    write=read(HERE/"write-costs.json")
    for f, packets in forecasts.items():
        labels={}
        for q in tasks[f]:
            t=task(q)
            ys=labels_raw[f][q]
            local={(0,int(i)):(k,p) for i,(k,p) in ys.items()} if f!="codestory" else {(j,i):(k,p) for j,i,k,p in ys}
            for (j,i),(k,p) in local.items():
                labels[t,j,i]=(k,aliases[f][t]["alias"][p-1])
        valid=set(labels) if f=="independent" else set(canonical[f])
        records=[]
        for t,j,i,base,paths,sources,reads,inspected,seen,oracle in packets:
            key=t,j,i
            if key not in valid:
                continue
            kind,tar=labels[key]
            br=base.index(tar)+1 if tar in base else 0
            ranks={"base":br}
            for m,p in zip(MODES,paths):
                assert p not in base
                ranks[m]=br or (len(base)+1 if p==tar else 0)
            if f!="independent":
                assert canonical[f][key]==ranks["original"]
            reach={h:(tar in all_p,tar in imp) for h,(all_p,imp) in zip(HORIZONS,oracle)}
            lengths={h:(len(all_p),len(imp)) for h,(all_p,imp) in zip(HORIZONS,oracle)}
            records.append(dict(task=t,section=j,node=i,kind=kind,n_base=len(base),ranks=ranks,
                                proposed={m:p is not None for m,p in zip(MODES,paths)},
                                source_changed=sources[0]!=sources[2],source_changed_one=sources[1]!=sources[2],
                                reads=reads,inspected=inspected,seen=seen,reach=reach,pool_sizes=lengths))
        assert valid=={(r["task"],r["section"],r["node"]) for r in records} and len(records)==len(valid)
        pair={}
        for control in ("original","one","same_source_name"):
            common=[r for r in records if r["proposed"]["four"] and r["proposed"][control]]
            pair[control]=dict(all=compare(records,control),both_propose=compare(common,control))
        comparisons[f]=dict(overall=summary(records),by_tool={k:summary([r for r in records if r["kind"]==k])
                            for k in ("read","edit")},paired=pair,write_cost=write[f],issued_prefixes=len(packets))
        detail[f]=records
    save(HERE/"per-action.json.gz",detail)
    save(HERE/"results.json",comparisons)
    for f,x in comparisons.items():
        a=x["overall"]
        print(f,a["n"],a["tasks"],{m:(v["hits"],v["new_correct"],v["added"]) for m,v in a["policies"].items()},
              "reach",{m:(v["sibling"],v["explicit"]) for m,v in a["oracle"].items()},
              "primary",x["paired"]["original"]["all"])


if __name__=="__main__":
    main()
