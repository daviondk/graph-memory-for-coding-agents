from collections import Counter,defaultdict
from random import Random
import sys
from choose import HERE,ROUND,read,save,sha

MODES=("promoted","typed","full","lru")

def val(r,metric):
    if metric=="h1":return int(r==1)
    if metric=="h3":return int(r>0)
    return 1/r if r else 0.

def stats(rows):
    out=dict(n=len(rows),tasks=len({v["id"] for v in rows}),modes={},reordered=sum(v["reordered"] for v in rows),
             no_leader=sum(v["no_leader"] for v in rows),outside=sum(v["outside"] for v in rows))
    for m in MODES:
        ranks=[r["rank"][m] for r in rows]
        out["modes"][m]=dict(hit1=ranks.count(1),hit3=sum(r>0 for r in ranks),mrr3=sum(val(r,"rr") for r in ranks)/len(ranks) if ranks else None)
    return out

def paired(rows):
    if not rows:return {}
    out={};ids=sorted({v["id"] for v in rows});by=defaultdict(list)
    for row in rows:by[row["id"]].append(row)
    for control in ("typed","full","lru"):
        gaps={met:[val(v["rank"]["promoted"],met)-val(v["rank"][control],met) for v in rows] for met in ("h1","h3","rr")}
        totals=[(len(by[q]),*[sum(val(v["rank"]["promoted"],met)-val(v["rank"][control],met) for v in by[q]) for met in ("h1","h3","rr")]) for q in ids]
        rng=Random(72055);bootstrap=[[],[],[]]
        for _ in range(20000):
            sample=rng.choices(totals,k=len(totals));den=sum(t[0] for t in sample)
            for i,arr in enumerate(bootstrap,1):arr.append(sum(t[i] for t in sample)/den)
        summary={}
        for (met,dif),draw in zip(gaps.items(),bootstrap):
            draw.sort()
            summary[met]=dict(win=sum(d>0 for d in dif),loss=sum(d<0 for d in dif),tie=sum(d==0 for d in dif),delta=sum(dif)/len(dif),ci=[draw[499],draw[19499]])
        out[control]=summary
    return out

def groups(rows):
    return {f:{k:stats([r for r in rows if r[f]==k]) for k in sorted({v[f] for v in rows})} for f in ("kind","repo")}

def main(verify):
    for f,expected in read(HERE/"seal.json").items():assert sha((HERE/f).read_bytes())==expected,f
    labels={"codestory":{q:{(j,i):(k,p) for j,i,k,p in ys} for q,ys in read(HERE/"actions.json.gz").items()}}
    for tag,loc in (("moat71","actions/closed-labels.json.gz"),("moat61","registers/observed-actions.json.gz")):
        labels[tag]={q:{(0,int(n)):(k,p) for n,(k,p) in ys.items()} for q,ys in read(ROUND/loc).items()}
    repo={"codestory":{r["id"]:r["repo"] for r in read(HERE/"roster.json.gz")["rows"]},
          "moat71":{r["id"]:r["repo"] for r in read(ROUND/"actions/roster.json.gz")},
          "moat61":{r["id"]:r["repo"] for r in read(ROUND/"registers/roster.json.gz")["rows"]}}
    forecasts=read(HERE/"predictions.json.gz");details={};results={}
    for tag,tasks in forecasts.items():
        rows=[]
        for q,pred in tasks.items():
            found=set()
            for v in pred:
                key=v["section"],v["node"]
                if key not in labels[tag][q]:continue
                kind,p=labels[tag][q][key];orders=v["modes"][kind];found.add(key)
                assert set(orders["promoted"])==set(orders["typed"]) and v["refs"]<=9
                rank={m:x.index(p)+1 if p in x else 0 for m,x in orders.items()}
                rows.append(dict(id=q,section=key[0],node=key[1],kind=kind,repo=repo[tag][q],rank=rank,
                                 reordered=orders["promoted"]!=orders["typed"],outside=v["leader"] is not None and v["leader"] not in orders["typed"],
                                 no_leader=v["leader"] is None,chain=v["chain"]))
            assert set(labels[tag][q])==found,(tag,q,set(labels[tag][q])-found)
        unique=[];seen=set()
        for v in rows:
            key=(v["id"],*v["chain"]) if v["chain"] else ("uncertified",v["id"],v["section"],v["node"])
            if key not in seen:seen.add(key);unique.append(v)
        once=unique if tag=="codestory" else rows
        details[tag]=rows
        results[tag]=dict(issues=len(tasks),primary=stats(once),all_appearances=stats(rows),certified=stats([v for v in unique if v["chain"]]),
                          by=groups(once),paired=paired(once),ids_without=sorted(set(tasks)-{r["id"] for r in once}))
    save(HERE/"per-action.json.gz",details,verify);save(HERE/"results.json",results,verify)
    for k,v in results.items():print(k,v["primary"],v["paired"]["typed"]["h1"])

if __name__=="__main__":main("--verify" in sys.argv)
