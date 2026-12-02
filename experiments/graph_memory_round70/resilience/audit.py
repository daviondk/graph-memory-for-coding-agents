"""Independent Fraction oracle, exhaustive deletions in cardinality order and mask-witness checks."""
import argparse
from collections import Counter
from fractions import Fraction
from itertools import combinations
import sys

from measure import HERE,evaluate,panels,read,save
from fixtures import random_cases
sys.path.insert(0,str(HERE.parent/"necessary"))
from ranges import bounds


def actual(events,keep):
    scores={}
    priority={}
    for j,(d,files) in enumerate(events):
        if keep&(1<<j):
            for idx,file in enumerate(files):
                scores[file]=scores.get(file,0)+Fraction(1,d)
                priority[file]=(-j,idx)
    return scores,priority


def order(scores,priority):
    return sorted(scores,key=lambda f:(-scores[f],*priority[f]))


def check(events,mandatory,k,reported):
    n=len(events)
    full=(1<<n)-1
    _,original_keys=actual(events,full)
    original=order(*actual(events,full))[:k]
    assert original==[f["file"] for f in reported]
    transitions={p:dict(any=None,present=None,absent=None,frozen_present=None) for p in original}
    earlier={p:[] for p in original}
    free=[j for j in range(n) if not mandatory&(1<<j)]
    cnt=Counter()
    counterexample=None
    for distance in range(len(free)+1):
        for choice in combinations(free,distance):
            removed=sum(1<<j for j in choice)
            scores,priority=actual(events,full^removed)
            pos=order(scores,priority)[:k]
            frozen=order(scores,original_keys)[:k]
            cnt["legal_masks"]+=1
            for p in original:
                v=transitions[p]
                if p not in pos:
                    typ="absent" if p not in scores else "present"
                    if v[typ] is None:
                        v[typ]=distance
                    if v["any"] is None:
                        v["any"]=distance
                    if typ=="present" and distance==v["present"]:
                        earlier[p].append(priority[p][0]!=original_keys[p][0])
                if p in scores and p not in frozen and v["frozen_present"] is None:
                    v["frozen_present"]=distance
    extremes=bounds(events,mandatory)
    for row in reported:
        p=row["file"]
        expected=transitions[p]
        for tag in ("any","present","absent"):
            proof=row[tag]
            got=proof[0] if proof else None
            assert got==expected[tag],(p,events,mandatory,k,tag,got,expected)
            if proof:
                distance,removed=proof
                assert distance==removed.bit_count() and not removed&mandatory
                # Deleting a non-supporter is never necessary for these witnesses.
                assert all(p in files for j,(_,files) in enumerate(events) if removed&(1<<j))
                scores,keys=actual(events,full^removed)
                assert p not in order(scores,keys)[:k]
                assert tag!="present" or p in scores
                assert tag!="absent" or p not in scores
                cnt["witnesses_checked"]+=1
        assert extremes[p]["can_be_absent"]==(expected["absent"] is not None)
        assert (extremes[p]["high"]<=k)==(expected["present"] is None)
        if earlier[p]:
            cnt["present_counterexamples"]+=1
            cnt["all_shortest_change_latest"]+=all(earlier[p])
        if expected["present"]!=expected["frozen_present"]:
            cnt["incorrect_present_distance_if_ties_frozen"]+=1
            counterexample=counterexample or dict(file=p,actual=expected["present"],frozen=expected["frozen_present"],
                                                  canonical=row["present"])
    return cnt,counterexample


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    rows=read(HERE/"rows.json.gz")
    results={}
    for label,panel in panels():
        counts=Counter()
        example=None
        for meta,observed in zip(panel,rows[label],strict=True):
            sid,cut,es,m,k=meta
            assert (sid,cut,m,k)==(observed["episode"],observed["end"],observed["mandatory"],observed["depth"])
            events=tuple((d,tuple(ps)) for _,d,ps in es)
            count,ex=check(events,m,k,observed["files"])
            counts.update(count)
            if ex and example is None:
                example=dict(episode=sid,end=cut,source_steps=observed["source_steps"],mandatory=m,**ex)
        results[label]=dict(counts=dict(counts),first_stale_tie_counterexample=example)
    synthetic={r["episode"]:r for r in rows["fixed"]}
    f=lambda name:next(x for x in synthetic[name]["files"] if x["file"]==1)
    assert f("eight-retractions")["present"]==[8,255] and f("eight-retractions")["absent"] is None
    assert f("absence-only")["present"] is None and f("absence-only")["absent"]==[6,63]
    assert f("earlier-tie")["present"]==[1,2]
    counts=Counter()
    for _,events,m,k in random_cases():
        outputs,_=evaluate(events,m,k)
        count,_=check(events,m,k,outputs)
        counts.update(count)
        counts["cases"]+=1
    results["random"]={"counts":dict(counts)}
    save(HERE/"audit.json",results,args.verify)
    print(results)
