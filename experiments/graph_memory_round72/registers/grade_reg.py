from collections import Counter,defaultdict
from random import Random
from statistics import median
import sys
from roster import HERE,ROUND,read,save,sha
from forecast import KS,MODES


def summary(rows):
    if not rows:return {}
    metrics={}
    for m in MODES:
        ranks=[r["ranks"][m] for r in rows]
        metrics[m]=dict(hit1=ranks.count(1),hit3=sum(bool(x) for x in ranks),mrr3=sum(1/x for x in ranks if x)/len(ranks),
                        covered=sum(r["covered"][m] for r in rows))
    return dict(n=len(rows),tasks=len({r["id"] for r in rows}),metrics=metrics)


def compare(rows,a,b):
    by=defaultdict(list);diff=[];changed=0
    for r in rows:
        d=bool(r["ranks"][a])-bool(r["ranks"][b])
        by[r["id"]].append(d);diff.append(d)
        changed+=r["addresses"][a]!=r["addresses"][b]
    blocks=[(len(v),sum(v)) for _,v in sorted(by.items())]
    rng=Random(72054);samples=[]
    for _ in range(20000):
        draw=rng.choices(blocks,k=len(blocks))
        samples.append(sum(d for n,d in draw)/sum(n for n,d in draw))
    samples.sort();ci=[samples[499],samples[19499]]
    failures=sum(any(x for x in v) for v in by.values())
    return dict(n=len(rows),tasks=len(blocks),wins=diff.count(1),losses=diff.count(-1),ties=diff.count(0),
                delta=sum(diff)/len(diff),ci95=ci,empirical_NI=ci[0]>-.01,degenerate_cluster_effect=all(d==0 for n,d in blocks),
                changed_lists=changed,tasks_with_hit_disagreement=failures,zero_bound_task_disagreement=(1-.05**(1/len(blocks))) if not failures else None)


def footprint(forecasts):
    allp=[r for s in forecasts.values() for r in s["forecasts"]]
    result={}
    def desc(seq):return dict(n=len(seq),mean=sum(seq)/len(seq),median=median(seq),max=max(seq),sum=sum(seq))
    for k in KS:
        rows=[r["sizes"][str(k)] for r in allp];n=[sum(v[:3]) for v in rows];assert max(n)<=3*k
        result[str(k)]=dict(total_refs=desc(n),T=desc([v[0] for v in rows]),R=desc([v[1] for v in rows]),S=desc([v[2] for v in rows]),
                            c=desc([v[3] for v in rows]),hist_refs=dict(Counter(n)),ceiling=3*k)
    result["full_raw"]=desc([r["raw"] for r in allp]);result["lru9"]=desc([r["lru"] for r in allp])
    return result


def grade(verify):
    for f,h in read(HERE/"seal.json").items():assert sha((HERE/f).read_bytes())==h,f
    forecasts=read(HERE/"forecasts.json.gz");labels=read(HERE/"observed-actions.json.gz");cohort=read(HERE/"roster.json.gz")
    info={v["id"]:v for v in cohort["rows"]}; rows=[]
    for q,markers in labels.items():
        indexed={r["node"]:r for r in forecasts[q]["forecasts"]}
        for ix,(kind,p) in markers.items():
            i=int(ix);f=indexed.get(i)
            data=f["by_type"][kind] if f else {u:{m:[] for m in MODES} for u in ("pred","pools")}
            orders=data["pred"]; ranks={m:o.index(p)+1 if p in o else 0 for m,o in orders.items()}
            rows.append(dict(id=q,node=i,kind=kind,repo=info[q]["repo"],release=info[q]["release"],ranks=ranks,
                             addresses=orders,covered={m:p in ps for m,ps in data["pools"].items()},root=bool(f and f["parent"] is None),
                             invalid=f is None))
    result=dict(selected=len(info),available=len(forecasts),full=summary(rows),roots=sum(r["root"] for r in rows),invalid_targets=sum(r["invalid"] for r in rows),
                targetless=sorted(set(forecasts)-{r["id"] for r in rows}),others={},comparisons={},footprint=footprint(forecasts))
    for k in ("kind","repo","release"):
        result["others"][k]={v:summary([r for r in rows if r[k]==v]) for v in sorted({r[k] for r in rows})}
    for m in MODES:
        if m!="k3":result["comparisons"][m]=compare(rows,"k3",m)
    # Forecast archive carries orders. Omit their second copy from graded rows.
    for r in rows:del r["addresses"]
    save(HERE/"per-action.json.gz",rows,verify);save(HERE/"results.json",result,verify)
    print(result["full"],result["comparisons"]["full"],result["footprint"]["3"]["total_refs"],result["footprint"]["full_raw"])

if __name__=="__main__":grade("--verify" in sys.argv)
