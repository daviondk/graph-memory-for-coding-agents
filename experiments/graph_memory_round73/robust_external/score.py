"""Grade frozen conditional recommendations; paired, issue-level uncertainty on a sampled action."""
from collections import Counter,defaultdict
from random import Random
import sys
from forecast import HERE,MODES,read,sha,store
COST=("worlds","top3_attributions","world_source_file_visits","decay_source_file_visits","borda_source_file_votes")

def val(r,mode,k):
    n=r["ranks"][mode]
    if k==1:return int(n==1)
    if k==3:return int(n>0)
    return 1/n if n else 0.

def levels(rows):
    return dict(n=len(rows),tasks=len({r["id"] for r in rows}),in_pool=sum(r["in_pool"] for r in rows),
                modes={m:dict(h1=sum(val(r,m,1) for r in rows),h3=sum(val(r,m,3) for r in rows),
                     mrr3=sum(val(r,m,0) for r in rows)/len(rows) if rows else None) for m in MODES})

def compare(rows,k,control):
    by=defaultdict(list)
    for r in rows:by[r["id"]].append(val(r,"world",k)-val(r,control,k))
    pairs=[(len(v),sum(v)) for _,v in sorted(by.items())]
    dif=[d for group in by.values() for d in group]
    if not dif:return dict(n=0)
    rng=Random(730521);samples=[]
    for _ in range(10000):
        sample=rng.choices(pairs,k=len(pairs))
        samples.append(sum(d for n,d in sample)/sum(n for n,d in sample))
    samples.sort()
    return dict(wins=sum(x>0 for x in dif),losses=sum(x<0 for x in dif),ties=dif.count(0),
                delta=sum(dif)/len(dif),ci95=[samples[249],samples[9749]])

def work(records):
    rows=list(records)
    return dict(requests=len(rows),**{k:sum(r["cost"][i] for r in rows) for i,k in enumerate(COST)})

def distinct(records):
    one={}
    for r in records:one.setdefault((r["id"],r["history"]),r)
    return one.values()

def evaluate(verify):
    for f,h in read(HERE/"prediction-seal.json").items():assert sha(HERE/f)==h
    p=read(HERE/"predictions.json.gz");ys=read(HERE/"actions.json.gz")
    roster=read(HERE/"roster.json.gz");a=read(HERE/"access.json")
    detail={};summary={}
    for key,rows in p.items():
        labels={}
        for q,tmp in ys[key].items():
            labels[q]={(0,int(i)):(t,p) for i,(t,p) in tmp.items()} if key=="moatless" else {(j,i):(t,p) for j,i,t,p in tmp}
        seen=set();occ=set();events=[];fresh=set(roster["disjoint"][key])
        repos={o["id"]:o["repo"] for o in roster["rows"][key]}
        matched_prefixes=[];uncert=0
        for r in rows:
            q,j,i=r["id"],r["section"],r["node"]
            if (j,i) not in labels[q]:continue
            occ.add((q,j,i))
            sig=(q,"chain",*r["chain"]) if r["chain"] else (q,"unique",j,i)
            if sig in seen:continue
            seen.add(sig)
            if not r["chain"]:uncert+=1
            t,file=labels[q][j,i];orders=r["orders"][t]
            assert set(orders)==set(MODES)
            assert all(len(v)<=3 and len(v)==len(set(v)) for v in orders.values())
            assert all(set(orders[m])<=set(r["pool"]) for m in ("world","full_vote","mean_vote","decay","borda"))
            ranks={m:v.index(file)+1 if file in v else 0 for m,v in orders.items()}
            events.append(dict(id=q,section=j,node=i,kind=t,in_pool=file in r["pool"],n_pool=len(r["pool"]),h=r["h"],
                ranks=ranks,certified=bool(r["chain"]),different_order=orders["world"]!=orders["decay"]))
            matched_prefixes.append(r)
        assert occ=={(q,j,i) for q,v in labels.items() for j,i in v},(key,len(occ),sum(map(len,labels.values())))
        part=[r for r in events if r["id"] in fresh]
        summary[key]=dict(selected=len(repos),access=Counter(a[key].values()),represented=len({r["id"] for r in events}),
            appearances=len(occ),unique_actions=len(events),uncertified_actions=uncert,by_repo={repo:levels([r for r in events if repos[r["id"]]==repo]) for repo in sorted(set(repos.values()))},
            by_type={t:levels([r for r in events if r["kind"]==t]) for t in ("read","edit")},overall=levels(events),
            paired={m:{str(k):compare(events,k,m) for k in (1,3)} for m in ("decay","mean_vote","full_vote","borda","promoted")},
            disjoint=dict(selected=len(fresh),stats=levels(part),pairs={str(k):compare(part,k,"decay") for k in (1,3)}),
            cost=dict(all_prefixes=work(rows),unique_prefix_histories=work(distinct(rows)),graded_actions=work(matched_prefixes),unique_graded_histories=work(distinct(matched_prefixes))),
            different_order=sum(r["different_order"] for r in events))
        detail[key]=events
    store(HERE/"per-action.json.gz",detail,verify);store(HERE/"results.json",summary,verify)
    for p,s in summary.items():print(p,s["overall"],s["paired"]["decay"],"disjoint",s["disjoint"]["pairs"])

if __name__=="__main__":evaluate("--verify" in sys.argv)
