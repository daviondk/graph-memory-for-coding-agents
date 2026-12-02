"""Exact expected useful reads, matched random arrival sensitivity and commit-ordered evaluation."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from math import isclose, sqrt
from pathlib import Path
import random
from statistics import mean, stdev
import sys

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent))
from grade import PRIMARY, load_data, resample, summary
from forecast import canonical, read_json, verified_rows

ALL=(*PRIMARY,"locagent")
SEED=78043
N=4096


def assemble():
    seen=verified_rows(ROOT,"predictions.jsonl.gz","prediction_manifest.json","prediction_jsonl_sha256")
    by={(r["method"],r["id"],r["run"]):r for r in seen}
    rows,_,_=load_data()
    eligible=[]
    for r in rows:
        if r["order"]=="forward":
            s=by[r["method"],r["id"],r["run"]]
            assert s["n"]==r["n"] and s["local"]==r.get("local",False)
            eligible.append({**r,"donor":s})
    return seen,eligible


def exact(rows):
    by=defaultdict(list)
    for r in rows:
        p=r["donor"]["opportunities"]
        probability=p/(p+1)
        by[r["method"]].append((probability,r["hit"]))
    return {m:{"extra":sum(p for p,_ in part), "hit":sum(p*h for p,h in part)} for m,part in by.items()}


def calendar_stats(rows):
    results={}
    for clock in ("time","day"):
        changed=[{**r,**r["donor"][clock]} for r in rows]
        collections={}
        for m in ALL:
            part=[r for r in changed if r["method"]==m]
            scores,_=summary(part)
            collections[m]={"scores":scores,"tasks_with_edge":len({r["id"] for r in part if r["edge"]})}
        pooled={name:{k:mean(collections[m]["scores"][name][k] for m in PRIMARY) for k in ("mean_F1","mean_P","mean_R")}
                | {k:sum(collections[m]["scores"][name][k] for m in PRIMARY) for k in ("slots","fourths","fourth_hits","TP")}
                for name in collections[ALL[0]]["scores"]}
        ci=resample([r for r in changed if r["method"] in PRIMARY],PRIMARY)
        assert isclose(ci["delta"],pooled["EDGE"]["mean_F1"]-pooled["MATCH"]["mean_F1"],abs_tol=1e-12)
        active=[r for r in changed if r["method"] in PRIMARY and r["edge"]]
        results[clock]={"systems":collections,"pooled":pooled,"conditional_case_bootstrap":ci,
                        "unique_tasks_with_edge":len({r["id"] for r in active}),
                        "unique_tasks_with_hit_from_edge":len({r["id"] for r in active if r["hit"]})}
    return results


def setup_mc(source,rows):
    ids=defaultdict(dict)
    for r in source:
        ids[r["repo"]][r["index"]]=r["id"]
    grouped=defaultdict(list)
    base_by=[0]*12
    denominator_by=[0]*12
    for r in rows:
        k=ALL.index(r["method"])*3+r["run"]-1
        base_by[k]+=r["base_tp"]
        denominator_by[k]+=r["base"]+r["g"]
        s=r["donor"]
        if r["n"]>=4:
            grouped[r["repo"],k].append((s["index"],s["seen_mask"],s["edge_mask"],int(s["local"]),r["hit"]))
    streams=[]
    for repo,id_by_ix in sorted(ids.items()):
        n=len(id_by_ix)
        assert set(range(n))==set(id_by_ix)
        streams.append((n,[grouped[repo,k] for k in range(12)]))
    return streams,base_by,denominator_by


def one_order(masks_by,streams,base,den):
    counts=[0]*12
    hits=[0]*12
    expected=[0.]*12
    for mask_by,(_,systems) in zip(masks_by,streams):
        for k,runs in enumerate(systems):
            total=[0]*4
            used=[0]*4
            target=[0]*4
            for i,seen,edge,local,hit in runs:
                mask=mask_by[i]
                cell=2*int(bool(mask&seen))+local
                total[cell]+=1
                target[cell]+=hit
                if mask&edge:
                    used[cell]+=1
                    counts[k]+=1
                    hits[k]+=hit
            expected[k]+=sum(u*t/n for n,u,t in zip(total,used,target) if n)
    output=[]
    for j in range(4):
        runs=range(3*j,3*j+3)
        f1=mean(2*(base[k]+hits[k])/(den[k]+counts[k]) for k in runs)
        matched=mean(2*(base[k]+expected[k])/(den[k]+counts[k]) for k in runs)
        output.append([sum(counts[k] for k in runs),sum(hits[k] for k in runs),f1,matched])
    return output


def earlier_mask(order):
    result=[0]*len(order)
    seen=0
    for i in order:
        result[i]=seen
        seen|=1<<i
    return result


def estimate(samples):
    ordered=sorted(samples)
    n=len(ordered)
    return {"mean":mean(ordered),"mc_se":stdev(ordered)/sqrt(n),"median":(ordered[n//2-1]+ordered[n//2])/2,
            "order_percentiles_2.5_97.5":[ordered[int(.025*n)],ordered[int(.975*n)]]}


def round_dif(x):
    return 0. if abs(x)<1e-12 else x


def delta_summary(d):
    return {**estimate(d),"positive":sum(x>0 for x in d),"equal":d.count(0.0),"negative":sum(x<0 for x in d)}


def run(verify):
    source,rows=assemble()
    truth=exact(rows)
    calendar=calendar_stats(rows)
    streams,base,den=setup_mc(source,rows)
    prior=read_json(ROOT.parent/"results.json")
    for direction in ("forward","reverse"):
        orders=[list(range(n)) for n,_ in streams]
        masks=[earlier_mask(order if direction=="forward" else order[::-1]) for order in orders]
        for m,(c,h,f,z) in zip(ALL,one_order(masks,streams,base,den)):
            archived=prior[direction][m]["scores"]
            assert all(isclose(v,w,abs_tol=1e-12) for v,w in zip((c,h,f,z),
                       (archived["EDGE"]["fourths"], archived["EDGE"]["fourth_hits"],
                        archived["EDGE"]["mean_F1"], archived["MATCH"]["mean_F1"])))
    rng=random.Random(SEED)
    values=[]
    for _ in range(N):
        masks=[]
        for n,_ in streams:
            order=list(range(n))
            rng.shuffle(order)
            masks.append(earlier_mask(order))
        values.append(one_order(masks,streams,base,den))
    outcomes={}
    for idx,m in enumerate(ALL):
        c,h,f,z=zip(*(s[idx] for s in values))
        d=[round_dif(a-b) for a,b in zip(f,z)]
        outcomes[m]={"extra":estimate(c),"hit":estimate(h),"edge":estimate(f),"match":estimate(z),
                     "delta":delta_summary(d),"exact":truth[m]}
    d=[round_dif(mean(a[2]-a[3] for a in v[:3])) for v in values]
    pooled={"delta":delta_summary(d), "edge":estimate([mean(a[2] for a in v[:3]) for v in values]),
            "match":estimate([mean(a[3] for a in v[:3]) for v in values]),
            "extra":estimate([sum(a[0] for a in v[:3]) for v in values]),
            "hit":estimate([sum(a[1] for a in v[:3]) for v in values]),
            "exact":{k:sum(truth[m][k] for m in PRIMARY) for k in ("extra","hit")}}
    cal=read_json(ROOT/"calendar.json")
    counts={}
    for repo in sorted({r["repo"] for r in cal["rows"]}):
        rr=[r for r in cal["rows"] if r["repo"]==repo]
        counts[repo]={"tasks":len(rr),"unique_days":len({r["day"] for r in rr}),"unique_timestamps":len({r["timestamp"] for r in rr})}
    results={"random_orders":N,"seed":SEED,"systems":list(ALL),"log_fields":["extra","hits","edge_F1","match_F1"],
             "orders":outcomes,"pooled_orders":pooled,"calendar":calendar,"time_coverage":counts}
    blob=canonical(values)
    if verify:
        assert results==read_json(ROOT/"results.json")
        assert blob==gzip.decompress((ROOT/"order-log.jsonl.gz").read_bytes())
        print("Verified",N,"full paired permutations, exact donor probabilities and both calendar schedules.")
    else:
        (ROOT/"results.json").write_text(json.dumps(results,indent=2,sort_keys=True)+"\n",encoding="utf-8")
        (ROOT/"order-log.jsonl.gz").write_bytes(gzip.compress(blob,mtime=0))
        print("Random order",pooled["delta"],"commit calendar",calendar["time"]["conditional_case_bootstrap"])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    run(p.parse_args().verify)
