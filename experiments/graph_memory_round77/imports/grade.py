"""Score immutable forecasts on previously established unique actions; cluster by issue."""
from collections import Counter
import numpy as np
from shared import HERE, PANEL, read, roster, save, sig, task
MODES = ("import_uses","name","hash","first_import")
ALL = (*MODES,"decay")


def summary(rows):
    assert rows
    n = len(rows)
    counts = Counter()
    for r in rows:
        counts[r["status"]] += 1
        counts["with_anchor"] += bool(r["anchor"])
        counts["with_directory"] += r["status"] in ("readable","empty_pool","syntax_unavailable")
        counts["with_candidate"] += r["added"]
        counts["with_import"] += r["n_imports"] > 0
        counts["reachable_sibling"] += r["reachable_sibling"]
        counts["reachable_import"] += r["reachable_import"]
        counts["name_import_differ"] += r["different_name"]
        counts["all_proposed_siblings"] += r["n_pool"]
    methods = {}
    for mode in ALL:
        ranks=[r["ranks"][mode] for r in rows]
        extras=sum(a>0 and not r["ranks"]["decay"] for r,a in zip(rows,ranks))
        proposed=sum(r["added"] for r in rows) if mode != "decay" else 0
        methods[mode]=dict(hits=sum(a>0 for a in ranks),mrr4=sum(1/a if a else 0 for a in ranks)/n,
                           new_correct=extras, added=proposed, added_precision=extras/proposed if proposed else None,
                           returned_slots=sum(r["base_n"] for r in rows)+proposed)
    return dict(n=n, tasks=len({r["task"] for r in rows}), statuses=counts, methods=methods)


def contrasts(rows):
    ids=sorted({r["task"] for r in rows})
    groups=np.array([ids.index(r["task"]) for r in rows])
    sizes=np.bincount(groups)
    draws=np.random.default_rng(77014).integers(len(ids),size=(20000,len(ids)))
    denom=sizes[draws].sum(axis=1)
    out={}
    for control in ALL[1:]:
        d=np.array([int(r["ranks"]["import_uses"]>0)-int(r["ranks"][control]>0) for r in rows])
        grouped=np.bincount(groups,weights=d)
        out[control]=dict(delta=float(d.mean()), macro_delta=float((grouped/sizes).mean()),
                          ci95=np.quantile(grouped[draws].sum(axis=1)/denom,[.025,.975]).tolist(),
                          wins=int((d>0).sum()),losses=int((d<0).sum()),ties=int((d==0).sum()),
                          tasks_with_wins=len(set(groups[d>0])), tasks_with_losses=len(set(groups[d<0])))
    return out


def evaluate():
    seal=read(HERE/"seal.json")
    assert all(sig(HERE/k)==h for k,h in seal["local"].items())
    assert all(sig(PANEL/k)==h for k,h in seal["legacy"].items())
    aliases=read(HERE/"aliases.json.gz")
    fixtures=read(HERE/"neighbours.json.gz")
    predictions=read(HERE/"predictions.json.gz")
    access=read(HERE/"access.json")
    old_preds,old_rows,old_labels=[read(PANEL/(f+".json.gz")) for f in ("predictions","per-action","actions")]
    included=roster()
    out,detail={},{}
    for panel,entries in included.items():
        perm={v["id"] for v in entries}
        base={(r["id"],r["section"],r["node"]):r for r in old_preds[panel] if r["id"] in perm}
        forecasts={(t,j,i):(s,a,mask,extra) for t,j,i,s,a,mask,extra in predictions[panel]}
        labels={q:({(0,int(i)):(k,p) for i,(k,p) in ys.items()} if panel=="moatless" else
                   {(j,i):(k,p) for j,i,k,p in ys}) for q,ys in old_labels[panel].items() if q in perm}
        rows=[]
        for r in old_rows[panel]:
            q=r["id"]
            if q not in perm:
                continue
            t,j,i=task(q),r["section"],r["node"]
            tool,p=labels[q][j,i]
            assert tool==r["kind"]
            ref=base[q,j,i]
            base_order=ref["orders"][tool]["decay"]
            old_rank=base_order.index(p)+1 if p in base_order else 0
            assert old_rank==r["ranks"]["decay"]
            status,anchor,keep,extras=forecasts[t,j,i]
            names=aliases[panel][t]["alias"]
            target=names[p-1] if names else None
            cols=fixtures[t].get(anchor,{}).get("candidates",[])
            pool={f for k,(f,*_) in enumerate(cols) if keep & (1<<k)}
            imported={f for k,(f,lex,v,_) in enumerate(cols) if keep & (1<<k) and v is not None}
            assert all((u in pool if pool else u is None) for u in extras)
            if names:
                assert pool.isdisjoint(names[f-1] for f in ref["pool"])
            hits={m:old_rank or (len(base_order)+1 if e is not None and e==target else 0)
                  for m,e in zip(MODES,extras)}
            rows.append(dict(task=t,section=j,node=i,kind=tool,status=status, anchor=anchor,
                             base_n=len(base_order),n_pool=len(pool),n_imports=len(imported),
                             added=bool(pool),reachable_sibling=target in pool,reachable_import=target in imported,
                             different_name=extras[0]!=extras[1],ranks=dict(**hits,decay=old_rank)))
        src_groups={r["repo"] for r in entries}
        assert len(rows)==len({(r["task"],r["section"],r["node"]) for r in rows})
        out[panel]=dict(assigned=len(perm), repositories=len(src_groups), overall=summary(rows),
                        by_tool={k:summary([r for r in rows if r["kind"]==k]) for k in ("read","edit")},
                        paired=contrasts(rows))
        detail[panel]=rows
    bodies=[v for tree in fixtures.values() for v in tree.values()]
    sources=dict(unique_tasks=len(fixtures), snapshots=sum(v["status"]=="ok" for v in access.values()),
                 archive_bytes=sum(v["bytes_received"] for v in access.values()),
                 requested=sum(v["requested"] for v in access.values()), anchors=len(bodies),
                 parsed=sum(v["ast"] for v in bodies), anchor_bytes=sum(v["n_bytes"] for v in bodies),
                 unique_blobs=len({v["blob_sha1"] for v in bodies}))
    save(HERE/"per-action.json.gz",detail)
    save(HERE/"results.json",dict(sources=sources,panels=out))
    for f,sec in out.items():
        print(f,sec["overall"],sec["paired"]["name"])
    print("sources",sources)


if __name__=="__main__":
    evaluate()
