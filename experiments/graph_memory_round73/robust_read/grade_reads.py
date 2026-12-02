from collections import Counter, defaultdict
from hashlib import sha256
from random import Random
import sys
from predict_reads import HERE,R72,R73,read,save
MODES=("world","full_vote","mean_vote","promoted","typed","lru")


def metric(rank, key):
    if key=="h3":
        return int(bool(rank))
    if key=="h1":
        return int(rank==1)
    return 1/rank if rank else 0.


def tabulate(rows):
    return dict(n=len(rows),in_pool=sum(r["in_pool"] for r in rows), modes={
        m:{k:sum(metric(r["rank"][m],k) for r in rows)/(len(rows) if k=="mrr3" else 1)
           for k in ("h3","h1","mrr3")} for m in MODES})


def pairs(rows):
    totals=defaultdict(list)
    for r in rows:
        totals[r["id"]].append(r)
    population=[totals[k] for k in sorted(totals)]
    out={}
    for control in ("mean_vote","full_vote","promoted"):
        for met in ("h3","h1","mrr3"):
            def gap(r):
                return metric(r["rank"]["world"],met)-metric(r["rank"][control],met)
            compact=[(len(v),sum(map(gap,v))) for v in population]
            rng=Random(73541)
            draws=[]
            for _ in range(10000):
                sample=rng.choices(compact,k=len(compact))
                draws.append(sum(x[1] for x in sample)/sum(x[0] for x in sample))
            draws.sort()
            diff=[gap(r) for r in rows]
            out[control+"/"+met]=dict(win=sum(d>0 for d in diff),loss=sum(d<0 for d in diff),
                    delta=sum(diff)/len(rows),ci=[draws[249],draws[9749]])
    return out


def evaluate(verify):
    for f,h in read(HERE/"seal.json").items():
        assert sha256((HERE/f).read_bytes()).hexdigest()==h
    labels={"moatless":{q:{(0,int(i)):(k,p) for i,(k,p) in ys.items()}
                        for q,ys in read(R73/"online/feedback.json.gz").items()},
            "codestory":{q:{(j,i):(k,p) for j,i,k,p in ys} for q,ys in read(R72/"leader/actions.json.gz").items()}}
    result,details={},{}
    for panel,pred in read(HERE/"predictions.json.gz").items():
        rows=[]
        appearances=set()
        seen=set()
        for v in pred:
            q,j,i=v["id"],v["section"],v["node"]
            if (j,i) not in labels[panel][q]:
                continue
            appearances.add((q,j,i))
            key=(q,"aligned",*v["chain"]) if v["chain"] else (q,"unique",j,i)
            if key in seen:
                continue
            seen.add(key)
            kind,p=labels[panel][q][(j,i)]
            orders=v["orders"][kind]
            ranks={m:o.index(p)+1 if p in o else 0 for m,o in orders.items()}
            rows.append(dict(id=q,node=i,section=j,kind=kind,in_pool=p in v["pool"],n_pool=len(v["pool"]),h=v["h"],
                         rank=ranks, changes_mean=set(orders["world"])!=set(orders["mean_vote"])))
        assert appearances=={(q,j,i) for q,ys in labels[panel].items() for j,i in ys}
        check=read(R73/"online/results.json") if panel=="moatless" else read(R72/"leader/results.json")["codestory"]
        stats=tabulate(rows)
        if panel=="codestory":
            for m in ("typed","promoted","lru"):
                base=check["primary"]["modes"][m]
                assert stats["modes"][m]["h3"]==base["hit3"] and stats["modes"][m]["h1"]==base["hit1"]
        else:
            assert [stats["modes"][m]["h1"] for m in ("typed","promoted")]==[213,228]
            assert stats["modes"]["promoted"]["h3"]==290
        details[panel]=rows
        result[panel]=dict(overall=stats,appearances=len(appearances),tasks=len({r["id"] for r in rows}),
            changed_top3_mean=sum(r["changes_mean"] for r in rows),paired=pairs(rows),
            by_kind={k:tabulate([r for r in rows if r["kind"]==k]) for k in ("read","edit")},
            by_pool={k:tabulate([r for r in rows if r["in_pool"]==t]) for k,t in (("in",True),("out",False))})
    save(HERE/"per-action.json.gz",details,verify)
    save(HERE/"results.json",result,verify)
    for panel,v in result.items():
        print(panel,v["overall"],v["paired"]["mean_vote/h3"],v["paired"]["promoted/h3"],v["changed_top3_mean"])


if __name__=="__main__":
    evaluate("--verify" in sys.argv)
