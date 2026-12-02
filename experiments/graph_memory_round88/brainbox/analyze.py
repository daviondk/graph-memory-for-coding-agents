"""Independently replay causal edge policies on sanitized events and audit native rank vectors."""
import argparse
import collections
import gzip
import json
import math
import platform
import random
import statistics
import time
from pathlib import Path

NATIVE = ["brainbox-off", "recency", "frequency", "bm25", "edgebank", "random"]
EXTRA = ["tool_transition", "file_transition"]


def linear_quantile(values, q):
    values = sorted(values)
    position = (len(values)-1)*q
    a = int(position)
    b = min(a+1,len(values)-1)
    return values[a]+(values[b]-values[a])*(position-a)


def summarize(rows, key):
    ranks = [r["ranks"][key] for r in rows]
    return {"N":len(rows), "MRR@10": sum(1/r for r in ranks if r)/len(rows),
            **{f"Recall@{k}":sum(0<r<=k for r in ranks)/len(rows) for k in [1,5,10]}}


def intervals(rows, key):
    clusters = collections.defaultdict(list)
    for r in rows:
        a,b = r["ranks"]["tool_transition"], r["ranks"][key]
        d = (1/a if a else 0)-(1/b if b else 0)
        clusters[r["instance"]].append(d)
    sums = [(sum(ds),len(ds)) for ds in clusters.values()]
    rng = random.Random(880219)
    deltas=[]
    for i in range(10000):
        sampled = rng.choices(sums,k=len(sums))
        deltas.append(sum(v for v,n in sampled)/sum(n for v,n in sampled))
    obs = [d for v in clusters.values() for d in v]
    tol = 1e-14
    return {"clusters":len(sums),"delta":statistics.mean(obs),"ci97.5":[linear_quantile(deltas,.0125),linear_quantile(deltas,.9875)],
            "events_win_tie_loss":[sum(v>tol for v in obs),sum(abs(v)<=tol for v in obs),sum(v < -tol for v in obs)],
            "tasks_win_tie_loss":[sum(v>tol for v,n in sums),sum(abs(v)<=tol for v,n in sums),sum(v < -tol for v,n in sums)]}


def run(folder):
    with gzip.open(folder/"p2_audit.json.gz","rt",encoding="utf-8") as f:
        fixture = json.load(f)
    native=json.loads((folder/"native.json").read_text(encoding="utf-8"))
    rows=[]
    costs=[]
    times=[]
    for repo in sorted({t["repo"] for t in fixture["tasks"]}):
        clock=0
        recent={}
        full=collections.defaultdict(collections.Counter)
        untyped=collections.defaultdict(collections.Counter)
        tasks=sorted((t for t in fixture["tasks"] if t["repo"]==repo),key=lambda t:(t["order"],t["id"]))
        for task in tasks:
            candidates=set(recent)
            previous=None
            tool=None
            official={p["index"]:p for p in task["probes"]}
            for index,kind,target in task["events"]:
                if kind=="tool":
                    tool=target
                    continue
                probe=official.pop(index)
                assert probe["gold"]==target and probe["size"]==len(candidates)
                assert probe["eligible"]==(target in candidates)
                recency=sorted(candidates,key=recent.__getitem__,reverse=True)
                genuine=probe.get("rankings",{})
                if probe["eligible"]:
                    assert sorted(genuine)==sorted(NATIVE)
                    assert genuine["recency"]==recency[:10]
                    assert all(len(p)==len(set(p)) and len(p)<=10 and set(p)<=candidates for p in genuine.values())
                native_ranks={k:p.index(target)+1 if target in p else 0 for k,p in genuine.items()}
                ranks={k:native_ranks.get(k,0) for k in NATIVE}
                begin=time.perf_counter_ns()
                prior=[4/(i+1) for i in range(len(recency))]
                harm=math.fsum(1/(i+1) for i in range(len(recency))) or 1
                prior={p:s/harm for p,s in zip(recency,prior)}
                edges=full.get((previous,tool),{})
                ranking=sorted(recency,key=lambda p:edges.get(p,0)+prior[p],reverse=True)[:10]
                times.append((time.perf_counter_ns()-begin)/1000)
                ranks["tool_transition"]=ranking.index(target)+1 if target in ranking else 0
                ablated=untyped.get(previous,{})
                ranking=sorted(recency,key=lambda p:ablated.get(p,0)+prior[p],reverse=True)[:10]
                ranks["file_transition"]=ranking.index(target)+1 if target in ranking else 0
                rows.append({"repo":repo,"instance":task["instance"],"index":index,"eligible":probe["eligible"],
                             "edge_has_support":any(p in edges for p in candidates),"ranks":ranks})
                if previous is not None:
                    full[previous,tool][target]+=1
                    untyped[previous][target]+=1
                clock+=1
                recent[target]=clock
                previous=target
            assert not official
        costs.append({"repo":repo,"files":len(recent),"context_keys":len(full),"counted_edges":sum(len(c) for c in full.values()),"transitions":sum(sum(c.values()) for c in full.values())})
    eligible=[r for r in rows if r["eligible"]]
    methods=NATIVE+EXTRA
    assert (len(rows),len(eligible))==(native["reproduced"]["coverage"]["p2"]["probes"],native["reproduced"]["coverage"]["p2"]["scored"])
    results={"format":1,"python":platform.python_version(),"all_events":len(rows),"eligible":len(eligible),
        "eligible_tasks":len({r["instance"] for r in eligible}),"total_tasks":len(fixture["tasks"]),
        "conditional":{k:summarize(eligible,k) for k in methods},"all":{k:summarize(rows,k) for k in methods},
        "contrasts":{k:intervals(eligible,k) for k in ["recency","brainbox-off"]},
        "eligible_with_transition_support":sum(r["edge_has_support"] for r in eligible),
        "memory_by_project":costs,
        "incremental_reader_microseconds_excludes_common_recency_sort":{"p50":linear_quantile(times,.5),"p95":linear_quantile(times,.95)},
        "by_project":{}}
    for repo in sorted({r["repo"] for r in rows}):
        rs=[r for r in eligible if r["repo"]==repo]
        results["by_project"][repo]={"eligible":len(rs),"all":sum(r["repo"]==repo for r in rows),"conditional":{k:summarize(rs,k) for k in methods}}
    for method in native["reproduced"]["methods"]:
        key=method["method"]
        for src,metric in [("mrr","MRR@10"),("recall1","Recall@1"),("recall5","Recall@5"),("recall10","Recall@10")]:
            assert abs(method["metrics"][src]-results["conditional"][key][metric])<1e-12
    # Compare all published P2 ranking metrics, and all 4 denominators, across both runs.
    old={m["method"]:m for m in native["original"]["methods"]}
    results["published_fidelity"]={"coverage_exact_all_labels":native["original"]["coverage"]==native["reproduced"]["coverage"],
        "max_metric_absolute_difference":{m["method"]:max(abs(v-old[m["method"]]["metrics"][k]) for k,v in m["metrics"].items())
        for m in native["reproduced"]["methods"]}}
    (folder/"results.json").write_text(json.dumps(results,indent=2)+"\n",encoding="utf-8")
    (folder/"ranks.jsonl.gz").write_bytes(gzip.compress(("\n".join(json.dumps(r,separators=(",",":")) for r in rows)+"\n").encode(),mtime=0))
    return results

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",nargs="?",type=Path,default=Path(__file__).resolve().parent)
    res=run(parser.parse_args().folder)
    print(json.dumps({k:res[k] for k in ["eligible","all_events","conditional","contrasts","published_fidelity"]},indent=2))
