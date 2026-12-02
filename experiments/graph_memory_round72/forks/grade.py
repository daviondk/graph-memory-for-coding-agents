"""After sealing both candidate lists, join the confirmed address at the current node."""
from collections import Counter, defaultdict
from pathlib import Path
import sys
from forecast import HERE,ROUND,PANELS,POLICIES,digest,load,store


def subset(rows):
    c=Counter()
    tasks=set()
    changed=set()
    opportunities=set()
    for task,node,r,_,_ in rows:
        tasks.add(task)
        if r["side_events"]:
            opportunities.add(task)
        left,right=r["local"],r["flat"]
        if left!=right:
            changed.add(task)
        c.update(dict(nodes=1,leaves=node["leaf"],side_record=bool(r["side_events"]),desc_record=bool(r["desc_events"]),
                      changed_order=left!=right,changed_set=set(left)!=set(right),
                      order_only=left!=right and set(left)==set(right),pool_expanded=bool(r["outside_pool"]),
                      outside_addresses=r["outside_pool"],strictly_side_pool_mentions=r["side_only_pool"],
                      shared_addresses=r["shared_local_side"],side_only_entered_slots=sum(v==2 for f,v in r["added"]),
                      already_local_entered_slots=sum(bool(v&1) for f,v in r["added"]),
                      descendant_only_entered_slots=sum(v==4 for f,v in r["added"]),
                      mixed_outside_entered_slots=sum(v==6 for f,v in r["added"]),
                      flat_nodes_with_exclusively_foreign=any(v==2 for v in r["flat_origins"])))
    c.update(dict(tasks=len(tasks),tasks_changed=len(changed),tasks_with_side_record=len(opportunities)))
    return dict(c)


def quality(rows):
    c=Counter(dict.fromkeys(("n","local_h1","flat_h1","local_h3","flat_h3","wins","losses","ties","both_empty"),0))
    tasks=set()
    switches=set()
    for task,node,r,pair,_ in rows:
        typ,p=pair
        left,right=r["local"],r["flat"]
        a=left.index(p)+1 if p in left else 0
        b=right.index(p)+1 if p in right else 0
        tasks.add(task)
        if bool(a)!=bool(b):
            switches.add(task)
        c.update(dict(n=1,local_h1=a==1,flat_h1=b==1,local_h3=bool(a),flat_h3=bool(b),wins=bool(b) and not a,
                      losses=bool(a) and not b,ties=bool(a)==bool(b),local_rr=1/a if a else 0,
                      flat_rr=1/b if b else 0,both_empty=not left and not right))
    n=len(rows)
    c.update(dict(tasks=len(tasks),tasks_with_hit_change=len(switches)))
    result=dict(c)
    result["mrr3_local"]=result.pop("local_rr",0)/n if n else None
    result["mrr3_flat"]=result.pop("flat_rr",0)/n if n else None
    result["delta_hit3"]=(result.get("wins",0)-result.get("losses",0))/n if n else None
    return result


def examples(rows):
    out={}
    for task,node,r,pair,mode in rows:
        if r["local"]==r["flat"]:
            continue
        masks=[v for f,v in r["added"]]
        topics=[]
        if 2 in masks:
            topics.append("exclusive_side_file")
        if any(v&1 for v in masks):
            topics.append("retained_address_promoted")
        if set(r["local"])==set(r["flat"]):
            topics.append("order_only")
        if mode=="pred" and pair:
            y=pair[1]
            if (y in r["local"])!=(y in r["flat"]):
                topics.append("hit_changed")
            elif y in r["local"] or y in r["flat"]:
                topics.append("hit_in_changed_list")
        for topic in topics:
            if topic not in out:
                out[topic]=dict(task=task,node=node["node"],leaf=node["leaf"],local=r["local"],flat=r["flat"],
                                added=r["added"],valid_goal=pair if mode=="pred" else None,
                                side_event_count=r["side_events"],desc_event_count=r["desc_events"])
    return out


def graded(panel,kind,mode):
    rows=[]
    for _,task,rec,mapping in panel:
        for node in rec["rows"]:
            if node[mode] is None:
                continue
            rows.append((task,node,node[mode][kind],mapping.get(str(node["node"])),mode))
    side=[r for r in rows if r[2]["side_events"]]
    leaf=[r for r in rows if r[1]["leaf"]]
    out=dict(all=subset(rows),leaves=subset(leaf),with_side_evidence=subset(side),examples=examples(rows))
    if mode=="pred":
        scored=[r for r in rows if r[3] is not None]
        out["confirmed"]=quality(scored)
        out["confirmed_with_side"]=quality([r for r in scored if r[2]["side_events"]])
        out["confirmed_leaves"]=quality([r for r in scored if r[1]["leaf"]])
        out["confirmed_changed_order"]=quality([r for r in scored if r[2]["local"]!=r[2]["flat"]])
        bytyp={t:quality([r for r in scored if r[3][0]==t]) for t in ("read","edit")}
        out["by_operation"]=bytyp
    return out


def main(verify):
    seal=load(HERE/"seal.json")
    assert all(digest(HERE/n)==h for n,h in seal.items())
    projections=load(HERE/"predictions.json.gz")
    inputs=load(HERE/"source.json.gz")
    allcases=[]
    structural={}
    for name,p in projections.items():
        labelsfile=ROUND/name/PANELS[name][1]
        assert digest(labelsfile)==inputs[name]["inputs"][PANELS[name][1]]
        truth=load(labelsfile)
        bank=load(ROUND/name/PANELS[name][0])
        for src in bank:
            t=src["id"]
            rec=p[t]
            nodes={n["id"]:n for n in src["nodes"]}
            earlier=set()
            cnt=Counter()
            eligible=False
            for v in rec["rows"] if rec["topological"] else ():
                i=v["node"]
                parents=set()
                j=nodes[i]["parent"]
                while j is not None:
                    parents.add(j)
                    j=nodes[j]["parent"]
                if earlier-parents:
                    eligible=True
                    cnt["previous_sibling_nodes"]+=1
                    cnt["previous_sibling_leaves"]+=v["leaf"]
                    cnt["previous_sibling_confirmed"]+=str(i) in truth[t]
                earlier.add(i)
            cnt["tasks_with_previous_sibling"]=int(eligible)
            structural[name,t]=cnt
        for task,record in sorted(p.items()):
            allcases.append((name,task,record,truth[task]))
    res={}
    for name in (*PANELS,"combined"):
        panel=[v for v in allcases if name=="combined" or v[0]==name]
        summary=Counter()
        for source,t,rec,truth in panel:
            summary.update(structural[source,t])
            summary.update(dict(tasks=1,branched_tasks=rec["branchpoints"]>0,branch_points=rec["branchpoints"],
                                raw_nodes=rec["raw_nodes"],valid_nodes=rec["valid_nodes"],leaves=rec["leaves"],
                                non_topological_tasks=not rec["topological"],unrooted_nodes=rec["raw_nodes"]-rec["valid_nodes"],
                                independent_timestamps=bool(rec["observed_timing_fields"])))
        result=dict(summary=dict(summary),methods={m:{v:graded(panel,m,v) for v in ("pred","ui")} for m in POLICIES})
        releases={}
        for rel in sorted({r[2]["release"] for r in panel}):
            relrows=[r for r in panel if r[2]["release"]==rel]
            by={}
            for m in POLICIES:
                s=graded(relrows,m,"pred")
                by[m]=dict(all=s["all"],confirmed=s["confirmed"],conditional=s["confirmed_with_side"])
            releases[rel]=dict(tasks=len(relrows),methods=by)
        result["releases"]=releases
        res[name]=result
    store(HERE/"results.json",res,verify)
    print({name:[section["summary"],{p:(s["pred"]["all"].get("changed_order",0),s["pred"]["confirmed"].get("n",0),
                s["pred"]["confirmed_with_side"].get("n",0),s["pred"]["confirmed"].get("wins",0),
                s["pred"]["confirmed"].get("losses",0),s["ui"]["leaves"].get("changed_order",0))
                for p,s in section["methods"].items()}] for name,section in res.items()})


if __name__=="__main__":
    main("--verify" in sys.argv)
