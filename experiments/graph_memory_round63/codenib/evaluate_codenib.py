"""Re-score all fixed paths with canonical labels, full-rank tails and the official context packing rule."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from math import ceil, floor
from pathlib import Path
import random
from statistics import mean
from bcy_inputs import SOURCES
from rank_codenib import (BASE, HERE, PROTOCOL_SHA, RANK_FILE, RANK_SHA, RECEIPT, RECEIPT_SHA,
                          checked_source, digest, read, write)

BUDGETS=(4000,8000,16000,32000)
METRICS=("Recall@1","Recall@5","Recall@10","Recall@20","Hit@5","MRR")+tuple(f"BCY@{b}" for b in BUDGETS)
NATIVE=("Recall@5","Recall@10","Recall@20","MRR")+tuple(f"BCY@{b}" for b in BUDGETS)
METHODS=("native","path","history","path_history","path_reassigned")
PAIRS=(("path_history","path"),("path_history","path_reassigned"),("history","native"),("path_history","native"),("path","native"),("path_history","history"))
CANONICAL=HERE/"source_audit"/"canonical.json.gz"
CANONICAL_SHA="a3e705fdbebeba23a5bcf99f17c4b40da122129da242b17c55314a2de0dd7517"


def collector(inputs,cache):
    # The reference code updates a shared manifest in this order; the latest release owns a shared snapshot.
    costs={}
    previous={}
    origins={}
    same=changed=0
    sources={}
    for release in SOURCES:
        record=read(cache/("costs-"+release+".json.gz"))
        assert record["archive_sha256"]==SOURCES[release]
        sources[release]={k:v for k,v in record.items() if k != "costs"}
        for q,vector in record["costs"].items():
            if q in costs:
                same+=vector==costs[q]
                changed+=vector!=costs[q]
            previous.setdefault(q,[]).append(release)
            costs[q]=vector
            origins[q]=release
    assert costs.keys()==inputs.keys()
    raw=checked_source(cache,RANK_FILE,RANK_SHA)
    published=checked_source(cache,RECEIPT,RECEIPT_SHA)
    assert tuple(published["metric_order"])==NATIVE
    assert published["evaluator"]["evaluator_revision"]==published["evaluator"]["scoring_revision"]=="07014c986f3deadb1548c62b32c0ffbe6a81465d"
    assert digest(CANONICAL)==CANONICAL_SHA
    gold=read(CANONICAL)
    predictions={r["sample_id"]:r for r in raw}
    order=published["case_order"]
    assert inputs.keys()==gold.keys()==predictions.keys()==set(order) and len(order)==345
    out={}
    for j,q in enumerate(order):
        task=inputs[q]
        official=gold[q]
        assert (task["repo"],task["base"],task["kind"])==(official["repo"],official["base"],official["kind"])
        assert task["anchors"]==sorted(set(official["anchors"])) or task["status"].startswith("edit_disabled_")
        targets=set(official["gold_files"]); assert len(targets)==len(official["gold_files"])>0
        allpaths=predictions[q]["ranked_files"]
        assert allpaths[:20]==task["paths"] and len(allpaths)==task["depth"]==published["cases"]["rerank_4b"]["ranking_depth"][j]
        assert len(set(allpaths))==len(allpaths)
        ranks=[i+1 for i,p in enumerate(allpaths) if p in targets]
        assert task["kind"]==published["task_type"][j]
        split=published["split"][j]
        assert split==("heldout" if sha256(q.encode()).digest()[0]%2 else "dev")
        out[q]=dict(gold_size=len(targets),gold_ranks=ranks,costs=costs[q],source=origins[q],split=split,
                    expected=published["cases"]["rerank_4b"]["metrics"][j])
    return dict(observations=out,baseline=published["methods"]["rerank_4b"]["metrics_all_selected"],
                provenance=dict(releases=sources,canonical_sha256=CANONICAL_SHA,receipt_sha256=RECEIPT_SHA,identical_overlaps=same,
                                differing_overlaps=changed,multiple_sources=sum(len(v)>1 for v in previous.values()),
                                missing_text_occurrences=sum(v is None for arr in costs.values() for v in arr)))


def score(proposed,ref):
    golden=set(ref["gold_ranks"])
    top=[i+1 for i,original in enumerate(proposed) if original+1 in golden]
    first=min(top or [r for r in golden if r>20] or [0])
    count=ref["gold_size"]
    out={f"Recall@{k}":sum(p<=k for p in top)/count for k in (1,5,10,20)}
    out.update({"Hit@5":int(bool(top and top[0]<=5)), "MRR":1/first if first else 0})
    for budget in BUDGETS:
        left=budget
        covered=0
        for index in proposed:
            item=ref["costs"][index]
            if item is None:
                continue
            header,body,separator=item
            if left>header and body>0 and index+1 in golden:
                covered+=1
            left-=header+body+separator
            if left<=0:
                break
        out[f"BCY@{budget}"]=covered/count
    return out


def quantile(values,p):
    x=p*(len(values)-1)
    return values[floor(x)]+(x-floor(x))*(values[ceil(x)]-values[floor(x)])


def compare(ids,a,b,inputs,ranks,grades,intervals):
    grouped=defaultdict(list)
    top_order=top_set=0
    by_metric=("Recall@5","MRR","BCY@8000")
    for q in ids:
        change=[grades[q][a][k]-grades[q][b][k] for k in by_metric]
        grouped[inputs[q]["repo"]].append(change)
        top_order+=ranks[q][a]!=ranks[q][b]
        top_set+=set(ranks[q][a][:5])!=set(ranks[q][b][:5])
    values=[v for batch in grouped.values() for v in batch]
    delta=[v[0] for v in values]
    out=dict(delta=mean(delta),project_macro=mean(mean(v[0] for v in batch) for batch in grouped.values()),
             wins=sum(v>0 for v in delta),losses=sum(v<0 for v in delta),ties=delta.count(0),
             changed_order=top_order,changed_top5_set=top_set,projects=len(grouped))
    if intervals:
        batches=[grouped[r] for r in sorted(grouped)]
        totals=[(len(v),*[sum(x[j] for x in v) for j in range(len(by_metric))]) for v in batches]
        intervals_out={k:[] for k in by_metric}
        rng=random.Random(63068)
        for _ in range(10000):
            draw=rng.choices(totals,k=len(totals));scale=sum(v[0] for v in draw)
            for j,k in enumerate(by_metric,1):
                intervals_out[k].append(sum(v[j] for v in draw)/scale)
        out["paired_cluster_intervals"]={}
        for j,k in enumerate(by_metric):
            draws=sorted(intervals_out[k])
            out["paired_cluster_intervals"][k]=[mean(v[j] for v in values),quantile(draws,.025),quantile(draws,.975)]
    return out


def summarize(inputs,ranks,coverage,labels):
    ref=labels["observations"]
    assert inputs.keys()==ranks.keys()==coverage.keys()==ref.keys()
    graded={}
    max_error={k:0 for k in NATIVE}
    errors=[]
    for q,r in ref.items():
        assert ranks[q]["native"]==list(range(20))
        graded[q]={m:score(ranks[q][m],r) for m in METHODS}
        for k,expected in zip(NATIVE,r["expected"],strict=True):
            diff=abs(graded[q]["native"][k]-expected)
            max_error[k]=max(max_error[k],diff)
            if diff>1e-6:
                errors.append([q,k,graded[q]["native"][k],expected])
        assert all(graded[q][m]["Recall@20"]==graded[q]["native"]["Recall@20"] for m in METHODS)
    if errors:
        raise ValueError(f"{len(errors)} mismatching receipt cells; first examples: {errors[:6]}")
    ids=sorted(inputs)
    groups={"overall":ids,"anchored":[q for q in ids if inputs[q]["anchors"]]}
    groups.update({kind:[q for q in ids if inputs[q]["kind"]==kind] for kind in SOURCES})
    groups.update({split:[q for q in ids if ref[q]["split"]==split] for split in ("dev","heldout")})
    groups.update({"repo:"+repo:[q for q in ids if inputs[q]["repo"]==repo] for repo in sorted({v["repo"] for v in inputs.values()})})
    summaries={}
    for group,qs in groups.items():
        stats={m:{k:mean(graded[q][m][k] for q in qs) for k in METRICS} for m in METHODS}
        if group=="overall":
            for k in NATIVE:
                assert abs(stats["native"][k]-labels["baseline"][k])<=1e-6
        comparisons={}
        for index,(a,b) in enumerate(PAIRS):
            comparisons[a+"-"+b]=compare(qs,a,b,inputs,ranks,graded,group=="overall" and index<4)
        counts=Counter(inputs[q]["status"] for q in qs)
        counts["with_anchor"]=sum(bool(inputs[q]["anchors"]) for q in qs)
        counts["historical_candidate"]=sum(coverage[q]["history_positive"]>0 for q in qs)
        counts["placebo_changed_assignment"]=sum(coverage[q]["assignments_changed"]>0 for q in qs)
        summaries[group]=dict(n=len(qs),coverage=dict(counts),metrics=stats,comparisons=comparisons)
    return graded,dict(summaries=summaries,max_native_cell_error=max_error,matched_native_cells=len(ids)*len(NATIVE))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--collect",action="store_true",help="Rebuild grades' projection from four corpus cost slices and CodeNib predictions/receipts")
    cli.add_argument("--cache",type=Path,default=BASE)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    seal=read(HERE/"seal.json")
    assert seal["protocol"]==digest(HERE/"PROTOCOL_RU.md")==PROTOCOL_SHA and seal["actor"]==digest(HERE/"rank_codenib.py")
    for k in ("inputs","ranks","coverage"):
        assert seal[k]==digest(HERE/(k+".json.gz"))
    inputs=read(HERE/"inputs.json.gz");ranks=read(HERE/"ranks.json.gz");coverage=read(HERE/"coverage.json.gz")
    if args.collect:
        result=collector(inputs,args.cache)
        if args.verify:
            assert read(HERE/"labels.json.gz")==result
        else:
            write(HERE/"labels.json.gz",result)
    graded,result=summarize(inputs,ranks,coverage,read(HERE/"labels.json.gz"))
    for name,obj in (("per-query.json.gz",graded),("results.json.gz",result)):
        if args.verify:
            assert read(HERE/name)==obj
        else:
            write(HERE/name,obj)
    print("Validated native cells",result["matched_native_cells"],"maximum error",max(result["max_native_cell_error"].values()))
    for m,v in result["summaries"]["overall"]["metrics"].items():
        print(m,v)
    for k,p in result["summaries"]["overall"]["comparisons"].items():
        print(k,p)
