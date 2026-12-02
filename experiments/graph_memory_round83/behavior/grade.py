"""Join the sealed recommendations to observed opens and summarize paired task differences."""
import argparse
from collections import Counter, defaultdict, deque
from statistics import mean

import numpy as np

from predict import ARMS, HERE, OLD, WIRE, digest, get, put, rankings, require


def reconcile():
    seal = get("seal.json")
    for base,key in ((HERE,"files"),(OLD,"r82")):
        for name,expected in seal[key].items():
            require(digest(base/name)==expected,"sealed input changed: "+name)
    require(tuple(seal["methods"])==ARMS and seal["wire_bytes"]==WIRE,"sealed format")


def task_ci(data):
    data = np.asarray(data,dtype=float)
    sampled = np.random.default_rng(830417).choice(data,(10000,len(data)))
    return np.quantile(sampled.mean(axis=1),[.025,.975]).tolist()


def project_ci(values):
    blocks = defaultdict(list)
    for project,val in values:
        blocks[project].append(val)
    tab = np.array([(sum(xs),len(xs)) for _,xs in sorted(blocks.items())])
    indices = np.random.default_rng(830417).integers(len(tab),size=(10000,len(tab)))
    boot = tab[indices].sum(axis=1)
    return dict(n=len(tab),ci=np.quantile(boot[:,0]/boot[:,1],[.025,.975]).tolist())


def summarize(tasks, selection, detail):
    active = [(t, meta["project"], [row for row in meta["calls"] if selection(row)])
              for t,meta in sorted(tasks.items())]
    active = [(t,p,rows) for t,p,rows in active if rows]
    if not active:
        return dict(tasks=0,n=0)
    coverage = Counter()
    for _,_,rows in active:
        for row in rows:
            for field in ("cold","visible","outside","full_search_buffer","full_read_buffer","break",
                          "used_break","changed","fresh","slots1","slots3","multi_read","after_first"):
                coverage[field] += row[field]
    out = dict(tasks=len(active),n=sum(len(rs) for _,_,rs in active),coverage=dict(coverage),
               changed_tasks=sum(any(x["changed"] for x in rs) for _,_,rs in active))
    for k in (1,3):
        task_scores = {a:[] for a in ARMS}
        total = Counter()
        for _,_,rows in active:
            for j,a in enumerate(ARMS):
                hits=sum(0<row["ranks"][j]<=k for row in rows)
                task_scores[a].append(hits/len(rows))
                total[a]+=hits
        out[str(k)]=dict(methods={a:dict(hits=total[a],macro=mean(task_scores[a])) for a in ARMS})
        comps = {}
        pairs = [(ARMS[0],a) for a in ARMS[1:]]
        if detail:
            pairs.append(("Window4","Window8"))
        for a,b in pairs if detail else pairs[:1]:
            sa,sb=task_scores[a],task_scores[b]
            delta = [x-y for x,y in zip(sa,sb,strict=True)]
            wins=losses=0
            j1,j2=ARMS.index(a),ARMS.index(b)
            for _,_,rows in active:
                for row in rows:
                    d=int(0<row["ranks"][j1]<=k)-int(0<row["ranks"][j2]<=k)
                    wins+=d>0
                    losses+=d<0
            rec=dict(delta=mean(delta),ci=task_ci(delta),task_wins=sum(d>0 for d in delta),
                     task_losses=sum(d<0 for d in delta),task_ties=delta.count(0.0),
                     row_wins=wins,row_losses=losses)
            if a==ARMS[0] and b=="Window8" and k==1:
                rec["projects"]=project_ci([(p,d) for (_,p,_),d in zip(active,delta,strict=True)])
            comps[a+"-"+b]=rec
        out[str(k)]["paired"]=comps
    return out


def evaluate(verify):
    reconcile()
    bank,targets,forecasts,roster = map(get,("inputs.json.gz","targets.json.gz","forecasts.json.gz","roster.json.gz"))
    require(set(bank)==set(targets)==set(forecasts)=={sid for sid,v in roster.items() if v["status"]=="included"},
            "all eligible sessions")
    tasks={"1":{},"2":{}}
    census = {run:Counter() for run in tasks}
    for sid, v in sorted(roster.items()):
        run = v["run"]
        c = census[run]
        c["raw_sessions"]+=1
        c["status_"+v["status"]]+=1
        if sid not in bank:
            continue
        c.update(v["counts"])
        local = []
        require(v["task"] not in tasks[run],"unique task in run")
        tasks[run][v["task"]]=dict(project=v["project"],calls=local)
        truth=dict(targets[sid])
        fs={cut:(starts,common,heads,size,meta) for cut,starts,common,heads,size,meta in forecasts[sid]}
        starts_seen = set()
        q,r=deque(maxlen=8),deque(maxlen=8)
        prior={}
        for cut,starts,receipts in bank[sid]:
            order = list(dict.fromkeys([x for _,ids in q for x in ids]+[x for _,x in r]))
            if starts:
                expected,common,heads,size,meta=fs.pop(cut)
                require(expected==starts and common==order[:3] and size==len(order),"candidate coverage")
                nq,nr,span,fresh=meta
                require(nq==len(q) and nr==len(r),"history sizes")
                rr=rankings(order,heads)
                require(rankings(common,heads)==rr,"compressed top 3")
                for i,start in enumerate(starts):
                    require(start not in starts_seen,"duplicate target")
                    starts_seen.add(start)
                    target=truth[start]
                    c["primary_starts" if not i else "additional_starts"]+=1
                    if not i:
                        c["primary_skipped"]+=not target
                    if not target:
                        continue
                    local.append(dict(primary=i==0,after_first=i!=0,multi_read=len(starts)>1,
                        start=start,cut=cut,ranks=[xs.index(target)+1 if target in xs else 0 for xs in rr],
                        cold=size==0,visible=target in order,outside=target not in order,slots1=min(1,size),
                        slots3=min(3,size),fresh=bool(fresh),full_search_buffer=nq==8,full_read_buffer=nr==8,
                        changed=heads[0]!=heads[1],used_break=bool(fresh and span<nq),**{"break":span<nq}))
            for end,start,payload in receipts:
                if start:
                    require(truth[start]==payload and start not in prior,"read completion matches label")
                    r.appendleft((end,payload))
                    prior[start]=payload
                else:
                    q.appendleft((end,payload))
        require(starts_seen==set(truth) and not fs and set(prior)=={s for s,p in truth.items() if p},
                "completed and attempted read accounting")
    task_data, result = {}, {}
    for run,t in tasks.items():
        prim=lambda row:row["primary"]
        result[run]=dict(archive=dict(census[run]),
                         primary=summarize(t,prim,True),
                         all=summarize(t,lambda row:True,False),
                         changed_primary=summarize(t,lambda row:prim(row) and row["changed"],False))
        task_data[run]={}
        for tid,v in t.items():
            task_data[run][tid]=dict(project=v["project"])
            for name,sel in (("primary",prim),("all",lambda row:True)):
                rs=[x for x in v["calls"] if sel(x)]
                task_data[run][tid][name]=dict(n=len(rs),changed=sum(r["changed"] for r in rs),
                        hits={a:[sum(0<r["ranks"][j]<=k for r in rs) for k in (1,3)]
                              for j,a in enumerate(ARMS)})
        c=result[run]["archive"]
        require(result[run]["all"]["n"]==c["read_accepted"] and
                result[run]["primary"]["n"]==c["primary_starts"]-c["primary_skipped"],
                "scoring denominator")
    put("task-metrics.json.gz",task_data,verify)
    put("results.json",result,verify)
    for run,v in result.items():
        p=v["primary"]
        print("run",run,"n",p["n"],"tasks",p["tasks"],"primary contrast",p["1"]["paired"]["OverlapSuffix-Window8"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    evaluate(cli.parse_args().verify)

