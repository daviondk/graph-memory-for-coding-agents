"""Join immutable reader decisions to the official multi-source relationship table."""
from collections import Counter, defaultdict
import csv
import gzip
import json
import math
import random
from statistics import median
import sys

import polars as pl
from packs import CACHE, DATA, HERE, MODES, RETR, load, sha


def save(name, value, verify):
    path = HERE / name
    body = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=None if name.endswith(".gz") else 2,
                       allow_nan=False) + "\n").encode()
    if verify:
        assert (gzip.decompress(path.read_bytes()) if name.endswith(".gz") else path.read_bytes()) == body, name
    else:
        path.write_bytes(gzip.compress(body, mtime=0) if name.endswith(".gz") else body)


def effect(rows, left, right):
    projects = defaultdict(list)
    for result in rows.values():
        d = int(result["arms"][left]["rank"] == 1) - int(result["arms"][right]["rank"] == 1)
        projects[result["repo"]].append(d)
    if not projects:
        return None
    raw = [v for k in sorted(projects) for v in projects[k]]
    groups = [(sum(projects[k]), len(projects[k])) for k in sorted(projects)]
    rng = random.Random(72072)
    macro_boot, micro_boot = [], []
    for _ in range(10000):
        sample = rng.choices(groups, k=len(groups))
        micro_boot.append(sum(x for x, _ in sample) / sum(n for _, n in sample))
        macro_boot.append(sum(x/n for x, n in sample) / len(groups))
    def interval(arr):
        a = sorted(arr)
        def percentile(p):
            x = p * (len(a)-1)
            lo = math.floor(x)
            return a[lo] + (x-lo) * (a[math.ceil(x)]-a[lo])
        return [percentile(.025), percentile(.975)]
    win, loss = raw.count(1), raw.count(-1)
    n = win + loss
    # Additional sensitivity for shared project difficulty. Flip complete observed repository sums.
    nonzero = [total for total, _ in groups if total]
    flips = [0]
    for total in nonzero:
        flips = [s+d for s in flips for d in (total,-total)]
    sign_p = sum(abs(v)>=abs(sum(nonzero)) for v in flips)/len(flips)
    return dict(n=len(raw), repos=len(groups), wins=win, losses=loss, ties=len(raw)-n,
                delta=sum(raw)/len(raw), ci=interval(micro_boot), equal_repo=sum(x/m for x,m in groups)/len(groups),
                equal_repo_ci=interval(macro_boot), mcnemar=min(1.,2*sum(math.comb(n,i) for i in range(1+min(win,loss)))/2**n),
                repo_sign_flip_p=sign_p,positive_repos=sum(v>0 for v in nonzero),negative_repos=sum(v<0 for v in nonzero),
                neutral_repos=len(groups)-len(nonzero))


def metrics(rows):
    counts = {}
    for mode in ("rrf", *MODES):
        arms=[r["arms"][mode] for r in rows.values()]
        counts[mode]=dict(n=len(arms),hit1=sum(t["rank"]==1 for t in arms),hit3=sum(t["rank"]<=3 for t in arms),
                          hit5=sum(t["rank"]<=5 for t in arms),mrr300=sum(1/t["rank"] for t in arms)/len(arms),
                          first_relation_match1=sum(t["chosen"]==v["first"] for t,v in zip(arms,rows.values())),
                          choice_changed=sum(t["chosen"]!=v["arms"]["rrf"]["chosen"] for t,v in zip(arms,rows.values())))
    return counts


def main(verify):
    seal=load(HERE/"output-seal.json")
    assert all(sha((HERE/name).read_bytes())==digest for name,digest in seal.items())
    plan=load(HERE/"packs.json.gz")
    receipts=[json.loads(line) for line in (HERE/"answers.jsonl").read_bytes().splitlines()]
    answers={row["pack"]:row for row in receipts}
    assert sorted(answers)==list(answers)==sorted(plan["packs"]) and len(receipts)==len(answers)
    native=load(RETR/"predictions.json.gz")
    assert plan["source_sha"]==sha((RETR/"predictions.json.gz").read_bytes())
    docids=native["docids"]
    with (CACHE/"evaluation_library.csv").open(encoding="utf-8-sig") as src:
        mapping={row["instance_id"]:sha(("r72-source/"+row["trace_key"]).encode())[:20] for row in csv.DictReader(src)}
    source=DATA/"SWEContextBench_Relationship.parquet"
    receipt=load(HERE.parents[1]/"graph_memory_round60/benchmark/source.json")
    assert sha(source.read_bytes())==receipt["official_tables"][source.name]
    matched=defaultdict(set)
    first={}
    for q,r in pl.read_parquet(source,columns=["related_instance_id","experience_instance_id"]).iter_rows():
        first.setdefault(q,mapping.get(r))
        if r in mapping:
            matched[q].add(mapping[r])
    repos=dict(pl.read_parquet(DATA/"SWEContextBench_Related_Lite.parquet",columns=["instance_id","repo"]).iter_rows())
    graded={}
    for q,z in plan["queries"].items():
        order=[docids[i] for i in native["queries"][q]["rrf"]]
        assert z["native"]==order[:5] and set(z["slots"])==set(order[:5]) and matched[q]
        row=dict(repo=repos[q],allowed=z["allowed"],gold=sorted(matched[q]),first=first[q],arms={},
                 distinct_primary_packs=z["allowed"] and z["packs"]["selected"]!=z["packs"]["recent"],
                 different_actions=z.get("different_actions",0))
        for mode in ("rrf",*MODES):
            pk=z["packs"].get(mode)
            ans=answers[pk]["digit"] if pk else None
            chosen=order[0] if ans is None else z["slots"][ans-1]
            rr=[chosen]+[file for file in order if file!=chosen]
            rank=next(i for i,f in enumerate(rr,1) if f in matched[q])
            row["arms"][mode]=dict(chosen=chosen,rank=rank)
        graded[q]=row
    all_pairs=(("selected","recent"),("selected","text"),("recent","text"),("text","rrf"),("selected","rrf"),("recent","rrf"))
    eligible={q:v for q,v in graded.items() if v["allowed"]}
    distinct={q:v for q,v in graded.items() if v["distinct_primary_packs"]}
    pools={"itt":graded,"eligible":eligible,"distinct_primary_packs":distinct}
    results={}
    for name,pool in pools.items():
        results[name]=dict(metrics=metrics(pool),comparisons={a+"-"+b:effect(pool,a,b) for a,b in all_pairs})
    results["projects"]={repo:metrics({q:r for q,r in graded.items() if r["repo"]==repo}) for repo in sorted(set(repos.values()))}
    costs={}
    for mode in MODES:
        ids=[r["packs"][mode] for r in plan["queries"].values() if r["allowed"]]
        calls=[answers[h] for h in ids]
        costs[mode]=dict(n=len(calls),input_tokens=sum(r["input_tokens"] for r in calls),
                         output_tokens=sum(r.get("output_tokens",0) for r in calls),
                         elapsed_s=sum(r.get("elapsed_s",0) for r in calls),
                         char_total=sum(plan["packs"][h]["chars"] for h in ids))
    costs["physical"]=dict(n=len(answers), input_tokens=sum(r["input_tokens"] for r in receipts),
                           valid_digits=sum(r["digit"] is not None for r in receipts),
                           cache_tokens=sum(r.get("timings",{}).get("cache_n",0) for r in receipts),
                           retry_errors=sum(len(r["errors"]) for r in receipts),
                           output_tokens=sum(r.get("output_tokens",0) for r in receipts),
                           elapsed_s=sum(r.get("elapsed_s",0) for r in receipts),
                           median_prompt_tokens=median(r["input_tokens"] for r in receipts))
    results["resources"]=costs
    comparisons={}
    for a,b in all_pairs:
        cells=Counter()
        for q,z in plan["queries"].items():
            if not z["allowed"]:
                continue
            v=graded[q]["arms"]
            cells.update(dict(different_choice=v[a]["chosen"]!=v[b]["chosen"],
                              different_prompts=z["packs"].get(a)!=z["packs"].get(b)))
        comparisons[a+"-"+b]=dict(cells)
    results["diagnostics"]=dict(query_and_candidate_pairs_with_different_event=sum(x["different_actions"] for x in graded.values()),
                                queries_with_different_event=sum(x["different_actions"]>0 for x in graded.values()),choices=comparisons,
                                positive_docs_per_query=dict(Counter(len(x["gold"]) for x in graded.values())))
    save("per-target.json.gz",graded,verify)
    save("results.json",results,verify)
    print(results["itt"]["metrics"],results["itt"]["comparisons"]["selected-recent"])


if __name__=="__main__":
    main("--verify" in sys.argv)

