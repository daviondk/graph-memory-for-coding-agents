"""After sealing forecasts, identify source sessions from the pinned public relations and score them."""
from collections import Counter,defaultdict
import csv
import math
import random
from statistics import mean
import sys
import polars as pl
from forecast import HERE,DATA,CACHE,EXP,load,save,sha


def paired(xs,repository):
    by=defaultdict(list)
    for q,x in xs.items():
        by[repository[q]].append(x)
    groups=[by[k] for k in sorted(by)]
    rng=random.Random(72043)
    effects=[]
    macros=[]
    for _ in range(10000):
        sample=rng.choices(groups,k=len(groups))
        effects.append(sum(map(sum,sample))/sum(map(len,sample)))
        macros.append(mean(mean(g) for g in sample))
    def ci(values):
        values.sort()
        def q(p):
            v=p*(len(values)-1)
            i=int(v)
            return values[i]+(v-i)*(values[i+1]-values[i])
        return [q(.025),q(.975)]
    win=sum(v>0 for v in xs.values())
    loss=sum(v<0 for v in xs.values())
    total=win+loss
    p=min(1.,2*sum(math.comb(total,i) for i in range(min(win,loss)+1))/2**total)
    return dict(delta=mean(xs.values()),ci=ci(effects),equal_repo=mean(mean(g) for g in groups),equal_repo_ci=ci(macros),
                wins=win,losses=loss,ties=len(xs)-total,mcnemar_exact=p)


def main(verify):
    seal=load(HERE/"seal.json")
    assert all(sha((HERE/n).read_bytes())==v for n,v in seal.items())
    prepared=load(HERE/"projection.json.gz")
    forecast=load(HERE/"predictions.json.gz")
    refs=load(HERE/"reference-control.json.gz")
    assert refs["raw"]==seal["predictions.json.gz"]
    docs=forecast["docids"]
    with (CACHE/"evaluation_library.csv").open(encoding="utf-8-sig") as src:
        mapping={row["instance_id"]:docs.index(sha(("r72-source/"+row["trace_key"]).encode())[:20]) for row in csv.DictReader(src)}
    related=DATA/"SWEContextBench_Relationship.parquet"
    assert sha(related.read_bytes())==load(EXP/"graph_memory_round60/benchmark/source.json")["official_tables"][related.name]
    allowed=defaultdict(set)
    first={}
    for q,d in pl.read_parquet(related,columns=["related_instance_id","experience_instance_id"]).iter_rows():
        first.setdefault(q,mapping.get(d))
        if d in mapping:
            allowed[q].add(mapping[d])
    repo=dict(pl.read_parquet(DATA/"SWEContextBench_Related_Lite.parquet",columns=["instance_id","repo"]).iter_rows())
    assert len(repo)==99 and repo.keys()==forecast["queries"].keys()
    ranks={}
    metrics=defaultdict(Counter)
    diag=Counter()
    for q,row in forecast["queries"].items():
        row["matching_masked_reference_control"]=refs["queries"][q]["order"]
        z=prepared["queries"][q]
        assert z["head"]==row["rrf"][:2]
        diag.update(dict(allowed=z["allowed"],near=z["eligible"],allowed_near=z["allowed"] and z["eligible"],
                         true_vs_control_diff_order=row["linked"]!=row["rewired"],
                         at_least_one_head_with_edges=any(any(g) for g in z["edges"]),head1_correct=row["rrf"][0] in allowed[q],
                         runner_only_correct=row["rrf"][0] not in allowed[q] and row["rrf"][1] in allowed[q],
                         near_runner_only_correct=z["allowed"] and z["eligible"] and row["rrf"][0] not in allowed[q] and row["rrf"][1] in allowed[q],
                         queries_with_reference_spans=bool(refs["queries"][q]["query_spans"])))
        assert allowed[q]
        ranks[q]=dict(repo=repo[q],positive=sorted(allowed[q]),first=first[q],arms={})
        for name,ids in row.items():
            assert sorted(ids)==list(range(300))
            r=1+min(ids.index(p) for p in allowed[q])
            ranks[q]["arms"][name]=r
            metrics[name].update(dict(hit1=r==1,hit3=r<=3,hit5=r<=5,hit10=r<=10,rr=1/r,
                                      first_gold_hit1=ids[0]==first[q],changes_from_rrf=ids[0]!=row["rrf"][0]))
    for m in metrics.values():
        m["mrr300"]=m.pop("rr")/len(ranks)
    results={}
    for method,baseline in (("linked","rewired"),("linked","flat"),("linked","rrf"),("linked_no_margin","rrf"),
                            ("rrf","issue"),("rrf","issue_closure"),("issue_with_references","matching_masked_reference_control")):
        xs={q:int(v["arms"][method]==1)-int(v["arms"][baseline]==1) for q,v in ranks.items()}
        results[method+"-"+baseline]=paired(xs,repo)
    save("per-target.json.gz",ranks,verify)
    save("results.json",dict(n=len(ranks),repos=len(set(repo.values())),metrics=dict(metrics),comparisons=results,
                             diagnostics=dict(diag),positive_counts=dict(Counter(len(allowed[q]) for q in ranks)),
                             reference_documents=refs["source_documents_with_reference_spans"]),verify)
    print({k:m['hit1'] for k,m in metrics.items()},dict(diag),results["linked-rewired"])


if __name__=="__main__":
    main("--verify" in sys.argv)
