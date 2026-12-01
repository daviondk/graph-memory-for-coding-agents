"""Post-outcome diagnostic of the best possible retrieval by promotion of supported alternatives."""
import argparse
from collections import Counter
from itertools import combinations
from statistics import mean
from collect import read,write


def promote(initial,paths,anchors,chosen):
    """Keep anchors at fixed positions and promote chosen mobile files, stably."""
    mobile=[i for i in initial if paths[i] not in anchors]
    sequence=iter([i for i in mobile if paths[i] in chosen]+[i for i in mobile if paths[i] not in chosen])
    return [next(sequence) if paths[i] not in anchors else i for i in initial]


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    gold=read("article-labels.json.gz")["rows"]
    source=read("article-source.json.gz")["rows"]
    actor=read("article-actor-inputs.json.gz")
    ranks=read("article-ranks.json.gz")
    detail={}
    for q,correct in gold.items():
        targets=set(correct)
        row=actor[q]
        paths=[p for p,_ in row["pool"]]
        anchors=set(row["stored"]["explicit"]["anchors"])
        events=row["stored"]["explicit"]["events"]
        history={rev:members for rev,_,members in source[q]["past"]}
        selected={rev for slots in events for rev,_,_ in slots}
        supported=set().union(*(set(history[rev]) for rev in selected))-anchors
        shortlist=set(paths)
        kept={paths[i] for slots in events for _,_,indices in slots for i in indices}
        assert supported & shortlist == kept
        actual=targets&kept
        counts=dict(gold=len(targets),gold_anchors=len(targets&anchors),gold_alternatives=len(targets-anchors),
                    gold_in_top20=len(targets&shortlist), alternatives_in_top20=len((targets-anchors)&shortlist),
                    gold_supported_anywhere=len(targets&supported), gold_supported_in_top20=len(actual))
        scores={}
        for origin in ("native","path"):
            order=ranks[q]["explicit"][origin]
            front={paths[i] for i in order[:5]}
            observed=len(targets & front)
            def hits(moved):
                upper=promote(order,paths,anchors,set(moved))
                assert all(upper[i]==order[i] for i in range(len(order)) if paths[order[i]] in anchors)
                return len(targets.intersection(paths[i] for i in upper[:5]))
            best=hits(actual)
            subsets=[c for n in range(len(actual)+1) for c in combinations(sorted(actual),n)]
            assert best==max(map(hits,subsets)) and best>=observed
            scores[origin]=dict(original_hits=observed,ceiling_hits=best,
                                supported_in_top5=len(actual&front),supported_in_6_20=len(actual-front),
                                improved=best>observed,recalled_original=observed/len(targets),
                                recalled_upper=best/len(targets))
        detail[q]=dict(counts=counts,origins=scores)
    totals={k:sum(r["counts"][k] for r in detail.values()) for k in next(iter(detail.values()))["counts"]}
    summary={}
    for origin in ("native","path"):
        rows=[r["origins"][origin] for r in detail.values()]
        d={k:sum(r[k] for r in rows) for k in ("original_hits","ceiling_hits","supported_in_top5","supported_in_6_20","improved")}
        d["original_recall5"]=mean(r["recalled_original"] for r in rows)
        d["upper_recall5"]=mean(r["recalled_upper"] for r in rows)
        d["maximum_gain"]=d["upper_recall5"]-d["original_recall5"]
        summary[origin]=d
    data=dict(design="post hoc oracle; allowed operation is stable promotion of supported non-anchor files within the same top20",
              count_unit="issue-path occurrences",sample_size=len(gold),counts=totals,baselines=summary,per_query=detail)
    write("opportunity.json",data,args.verify)
    print(totals,summary)


if __name__=="__main__":
    main()
