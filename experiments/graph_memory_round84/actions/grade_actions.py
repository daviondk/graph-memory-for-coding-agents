"""Join the sealed read-start choices to native opens; resample tasks or projects."""
import argparse
from collections import Counter, defaultdict

import numpy as np

from forecast_actions import ARMS,HERE,OLD,WIRE,audit_histories,digest,get,previous,put,require

SEED=840317


def summarize(tasks,predicate,all_intervals):
    active=[]
    for tid,v in sorted(tasks.items()):
        selected=[r for r in v["rows"] if predicate(r)]
        if selected:
            active.append((tid,v["project"],selected))
    if not active:
        return dict(n=0,tasks=0)
    total=Counter()
    for _,_,rs in active:
        for row in rs:
            total.update({key:v for key,v in row.items() if key!="ranks"})
    out=dict(n=total["observations"],tasks=len(active),projects=len({p for _,p,_ in active}),
             coverage=dict(total),tasks_active=sum(any(r["activated"] for r in rs) for _,_,rs in active),
             tasks_changed=sum(any(r["changed"] for r in rs) for _,_,rs in active))
    n=len(active)
    sampled=np.random.default_rng(SEED).integers(n,size=(10000,n))
    for k in (1,3):
        m=[]
        count=np.zeros(len(ARMS),dtype=int)
        for _,_,rs in active:
            hits=np.array([sum(0<r["ranks"][i]<=k for r in rs) for i in range(len(ARMS))])
            count+=hits
            m.append(hits/len(rs))
        mat=np.array(m)
        measures={a:dict(hits=int(count[i]),macro=float(mat[:,i].mean())) for i,a in enumerate(ARMS)}
        contrasts={}
        for i in range(1,len(ARMS) if all_intervals else 2):
            d=mat[:,0]-mat[:,i]
            win=loss=0
            for _,_,rs in active:
                for r in rs:
                    delta=int(0<r["ranks"][0]<=k)-int(0<r["ranks"][i]<=k)
                    win+=delta>0
                    loss+=delta<0
            rec=dict(delta=float(d.mean()),ci=np.quantile(d[sampled].mean(axis=1),[.025,.975]).tolist(),
                     task_wins=int((d>0).sum()),task_losses=int((d<0).sum()),task_ties=int((d==0).sum()),
                     wins=win,losses=loss,ties=out["n"]-win-loss)
            if i==1 and k==1:
                groups=defaultdict(list)
                for (_,p,_),val in zip(active,d,strict=True):
                    groups[p].append(val)
                vals=np.array([(sum(xs),len(xs)) for _,xs in sorted(groups.items())])
                ids=np.random.default_rng(SEED).integers(len(vals),size=(10000,len(vals)))
                sums=vals[ids].sum(axis=1)
                rec["project_ci"]=np.quantile(sums[:,0]/sums[:,1],[.025,.975]).tolist()
            contrasts[ARMS[i]]=rec
        out[str(k)]=dict(methods=measures,next_minus=contrasts)
    return out


def evaluate(verify):
    seal=get("seal.json")
    require(tuple(seal["methods"])==ARMS and seal["wire_bytes"]==WIRE and seal["r83_feature_code"]==digest(OLD/"predict.py"),"method seal")
    require(all(digest(HERE/f)==h for f,h in seal["files"].items()),"sealed file changed")
    inputs,targets,forecasts,roster=map(get,("inputs.json.gz","targets.json.gz","forecasts.json.gz","roster.json.gz"))
    require(set(inputs)==set(targets)==set(forecasts)=={s for s,v in roster.items() if v["status"]=="included"},"roster")
    tasks={"3":{},"4":{}}
    counts={p:Counter() for p in tasks}
    for sid,meta in sorted(roster.items()):
        run=meta["run"]
        c=counts[run]
        c["author_sessions"]+=1
        c["status_"+meta["status"]]+=1
        if sid not in inputs:
            continue
        c.update(meta["counts"])
        local=[]
        tid=meta["task"]
        require(tid not in tasks[run],"unique task in run")
        tasks[run][tid]=dict(project=meta["project"],rows=local)
        data=inputs[sid]
        at=audit_histories(data)
        truth=dict(targets[sid])
        fs={rec[0]:rec for rec in forecasts[sid]}
        seen=set()
        confirmed={}
        for cut,starts,receipts in data:
            for _,s,x in receipts:
                if s:
                    confirmed[s]=x
            if not starts:
                continue
            c["multi_read_blocks"]+=len(starts)>1
            q,r,edges=at(cut)
            pool=list(dict.fromkeys([x for _,xs in q for x in xs]+[x for _,x,_ in r]+
                                    [x for _,a,b in edges for x in (b,a)]))
            _,beg,first,heads,n,vec=fs.pop(cut)
            require(beg==starts and len(pool)==n and pool[:3]==first and all(h in pool or (not h and not pool) for h in heads),"prefix budget")
            rr=previous.rankings(pool,heads)
            require(previous.rankings(first,heads)==rr,"compact decoding")
            c["primary_starts"]+=1
            c["primary_failed_or_unaddressed"]+=not truth[starts[0]]
            for i,s in enumerate(starts):
                require(s not in seen,"unique read row")
                seen.add(s)
                target=truth[s]
                if not target:
                    continue
                prebase={x for _,xs in q for x in xs}|{x for _,x,_ in r}
                local.append(dict(observations=1,primary=i==0,additional=i>0,
                    multi_read=len(starts)>1,cold=n==0,visible=target in pool,outside=target not in pool,
                    only_in_edges=target in pool and target not in prebase,
                    activated=bool(vec[4]),changed=heads[0]!=heads[1],
                    changed_marginal=heads[0]!=heads[2],changed_last_successor=heads[0]!=heads[3],
                    graph_full=len(edges)==16,graph_empty=not edges,fresh=bool(vec[3]),
                    slots1=min(1,n),slots3=min(3,n),ranks=[ls.index(target)+1 if target in ls else 0 for ls in rr]))
        require(not fs and seen==set(truth) and confirmed=={s:t for s,t in truth.items() if t},"success accounting")
    task_data={}
    result={}
    tasksets=[set(v) for v in tasks.values()]
    shared=tasksets[0]&tasksets[1]
    result["shared_tasks"]=len(shared)
    for run,t in tasks.items():
        p=lambda row:row["primary"]
        primary=summarize(t,p,True)
        all_reads=summarize(t,lambda r:True,False)
        changed=summarize(t,lambda row:row["primary"] and row["changed"],False)
        require(primary.get("n",0)==counts[run]["primary_starts"]-counts[run]["primary_failed_or_unaddressed"]
                and all_reads.get("n",0)==counts[run]["read_accepted"],"primary/all denominators")
        result[run]=dict(primary=primary,all_reads=all_reads,changed_primary=changed,archive=dict(counts[run]))
        task_data[run]={}
        for tid,v in sorted(t.items()):
            rec={"project":v["project"]}
            for name,subset in (("primary",[r for r in v["rows"] if r["primary"]]),("all_reads",v["rows"])):
                rec[name]=dict(n=len(subset),activated=sum(r["activated"] for r in subset),
                               changed=sum(r["changed"] for r in subset),
                               hits={a:[sum(0<r["ranks"][j]<=k for r in subset) for k in (1,3)]
                                     for j,a in enumerate(ARMS)})
            task_data[run][tid]=rec
        print(run,primary["n"],primary["tasks"],primary["1"]["next_minus"]["Window2"] if primary["n"] else None)
    put("results.json",result,verify)
    put("task-metrics.json.gz",task_data,verify)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    evaluate(cli.parse_args().verify)

