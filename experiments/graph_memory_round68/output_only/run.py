"""Find a minimum original subgraph for the two externally returned top-three lists."""
import argparse
from collections import Counter
from functools import lru_cache
from itertools import combinations
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"archive"))
from project import intervention_masks, options
from measure import load, ordered, write
from solve import keep_paths, oracle, total_edges


def trim(events, chosen):
    return tuple((d, tuple(p for p in members if (i,p) in chosen))
                 for i,(d,members) in enumerate(events))


def answer(graph, mask, pool, protected, imports):
    width = min(2, max(0, min(3,pool)-protected))
    before = oracle(graph,mask,width)
    return (ordered(pool,protected,before,()), ordered(pool,protected,before,imports))


@lru_cache(maxsize=4096)
def minimize(events,cold,pool,protected,imports):
    width = min(2, max(0,min(3,pool)-protected))
    pairs,banks,_ = options(events,cold,width)
    masks = sorted({m for pair in pairs for m in pair})
    target = {m:answer(events,m,pool,protected,imports) for m in masks}
    visible = {p for pair in target.values() for series in pair for p in series}
    loc = [(i,p) for i,(_,group) in enumerate(events) for p in group if p in visible]
    def fits(graph):
        return all(answer(graph,m,pool,protected,imports)==pair for m,pair in target.items())
    chosen = set(loc)
    for position in loc:
        tentative = chosen-{position}
        if fits(trim(events,tentative)):
            chosen = tentative
    greedy = trim(events,chosen)
    best = min((greedy,banks["joint"]),key=total_edges)
    assert fits(best)
    size = total_edges(best)
    visited = 0
    lower = 0
    for cardinality in range(size):
        lower = cardinality
        for combination in combinations(loc,cardinality):
            if visited >= 200000:
                return banks,greedy,best,lower,size,visited,False
            visited += 1
            g = trim(events,set(combination))
            if fits(g):
                return banks,greedy,g,cardinality,cardinality,visited,True
    return banks,greedy,best,size,size,visited,True


def measure(dataset,panel):
    base = HERE.parent/"event_retraction"/dataset
    bank,cold,reference = [load(base/n) for n in ("bank.json.gz","spare.json.gz","oracle.json.gz")]
    counts,table,records = Counter(),{},{}
    for trace, stream in sorted(bank.items()):
        prior = None
        for row,spare,ref in zip(stream,cold[trace],reference[trace],strict=True):
            step,source,pool,h,imports = row[:5]
            assert step == spare[0] == ref[0]
            prev,hot = spare[panel+1],row[panel+5]
            ballots = prev+hot
            events = tuple((d,tuple(ps)) for _,d,ps in ballots)
            masks = intervention_masks(len(prev),len(hot))
            width = min(2,max(0,min(3,pool)-h))
            sig = (source,pool,h,tuple(imports),tuple(e[0] for e in ballots),events,len(prev))
            version = sig != prior
            prior = sig
            banks,greedy,best,lo,hi,visits,exact = minimize(events,len(prev),pool,h,tuple(imports))
            policies = dict(full=events,union=banks["winner_union"],strict=banks["joint"],empty=keep_paths(events,set()),
                            greedy=greedy,output_min=best)
            varied = any(ref[panel+1][0][0][1:] != triple[1:] for pair in ref[panel+1] for triple in pair)
            counts["states"] += 1
            if version:
                counts["versions"] += 1
                counts["versions_with_changing_output"] += varied
                counts["max_subset_trials"] = max(counts["max_subset_trials"],visits)
                counts["unproven"] += not exact
                records[f"{trace}/{step}"] = [pool,h,imports,len(prev),ballots,best,lo,hi]
            for label,g in policies.items():
                stat = table.setdefault(label,Counter())
                output_bad,search_bad = False,False
                for m,official in zip(masks,ref[panel+1],strict=True):
                    for mode,t in zip(m,official,strict=True):
                        prefix = oracle(g,mode,width)
                        res = answer(g,mode,pool,h,imports)
                        wrong = res != (tuple(t[1]),tuple(t[2]))
                        search_bad |= prefix != tuple(t[0][:width])
                        output_bad |= wrong
                        stat["wrong_queries"] += wrong
                        stat["queries"] += 1
                if label != "empty":
                    assert not output_bad
                if version:
                    stat["edges"] += total_edges(g)
                    stat["changing_edges"] += total_edges(g) if varied else 0
                    stat["versions_inexact_search"] += search_bad
                    stat["versions_inexact_outputs"] += output_bad
    return dict(counts=dict(counts),methods={k:dict(v) for k,v in table.items()}),records


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts,records={},{}
    for dataset,label in (("","SWE-agent"),("claude","Claude-Code")):
        for i,mode in enumerate(("fresh","retained")):
            key=label+"-"+mode
            facts[key],records[key]=measure(dataset,i)
            print(key,facts[key]["counts"],{m:(s["edges"],s["versions_inexact_search"]) for m,s in facts[key]["methods"].items()},flush=True)
    write(HERE/"results.json",facts,args.verify)
    write(HERE/"projection.json.gz",records,args.verify)
