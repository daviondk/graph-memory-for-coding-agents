"""Evaluate preserved event provenance, two-winner approximations, and archive backfill against original names."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import hashlib
import itertools
from pathlib import Path

from bank import HERE, read, store


def search_pair(events,allow=None):
    weight=Counter()
    for event_id,den,paths in reversed(events):
        for p in paths:
            if allow is None or p in allow:
                weight[p]+=Fraction(1,den)
    return sorted(weight,key=weight.__getitem__,reverse=True)[:2]


def show(n,h,pair,imports):
    def order(other):
        moves=list(dict.fromkeys(pair+other))[:2]
        return list(itertools.islice(itertools.chain(range(1,h+1),moves,
            (i for i in range(h+1,n+1) if i not in moves)),3))
    return [pair,order([]),order(imports)]


def blank():
    return dict(n=0,changed_search=0,changed_combined=0,backup_after_vote=0,backup_in_top3=0,
        newly_visible_backup=0,backfill_changes_top3=0,methods={})


def add(summary,truth,ghost,original,methods):
    _,search,gold=truth
    visible=set(truth[0])-set(original[0])
    summary["n"]+=1
    summary["changed_search"]+=search!=original[1]
    summary["changed_combined"]+=gold!=original[2]
    summary["backup_after_vote"]+=bool(visible)
    summary["backup_in_top3"]+=bool(visible.intersection(gold))
    summary["newly_visible_backup"]+=bool(visible.intersection(set(gold)-set(original[2])))
    summary["backfill_changes_top3"]+=gold!=ghost[2]
    for k,res in methods.items():
        score=summary["methods"].setdefault(k,dict(pair_errors=0,search_top3_errors=0,combined_top3_errors=0))
        score["pair_errors"]+=res[0]!=truth[0]
        score["search_top3_errors"]+=res[1]!=truth[1]
        score["combined_top3_errors"]+=res[2]!=truth[2]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--directory",type=Path,default=HERE)
    args=parser.parse_args()
    folder=args.directory
    seal=read(folder/"seal.json")
    for f in ("bank.json.gz","spare.json.gz","oracle.json.gz"):
        assert hashlib.sha256((folder/f).read_bytes()).hexdigest()==seal[f]["sha256"]
    bank,spare,oracle=[read(folder/f) for f in ("bank.json.gz","spare.json.gz","oracle.json.gz")]
    results={}
    for w,mode in enumerate(("fresh","stale")):
        scopes={c:blank() for c in ("single","all_masks","single_unique","all_masks_unique","refill_single","refill_all_masks")}
        seen=set();physical=defaultdict(Counter);trace_counts=defaultdict(Counter)
        cost=Counter();hist=Counter();examples={}
        for trace,stream in sorted(bank.items()):
            for row,extra,reference in zip(stream,spare[trace],oracle[trace],strict=True):
                step,source,n,h,imports,*windows=row
                active=windows[w];backup=extra[w+1]
                assert extra[0]==reference[0]==step
                assert len(active)<=3 and len(backup)<=3
                hist[len(active)]+=1
                cost["states"]+=1
                cost["with_events"]+=bool(active)
                cost["with_two_or_more"]+=len(active)>=2
                cost["active_event_rows"]+=len(active)
                cost["active_candidate_references"]+=sum(len(ev[2]) for ev in active)
                cost["original_returned_paths"]+=sum(ev[1] for ev in active)
                cost["spare_event_rows"]+=len(backup)
                cost["spare_candidate_references"]+=sum(len(ev[2]) for ev in backup)
                cost["with_spare"]+=bool(backup)
                occurrences=Counter(p for ev in active for p in ev[2])
                cost["states_with_overlapping_event_paths"]+=any(v>1 for v in occurrences.values())
                original=reference[w+1][0][0]
                pairs=original[0]
                for mask,(truth,refill) in enumerate(reference[w+1]):
                    removed=[e for j,e in enumerate(active) if mask&(1<<j)]
                    rest=[e for j,e in enumerate(active) if not mask&(1<<j)]
                    exact=show(n,h,search_pair(rest),imports)
                    archive=show(n,h,search_pair((backup+rest)[-3:]),imports)
                    assert exact==truth and archive==refill
                    touched={p for e in removed for p in e[2]}
                    cheap={
                        "event_bank": exact,
                        "unchanged": original,
                        "clear_search": show(n,h,[] if mask else pairs,imports),
                        "drop_if_mentioned": show(n,h,[p for p in pairs if p not in touched],imports),
                        "revote_old_winners": show(n,h,search_pair(rest,set(pairs)),imports)}
                    complete=dict(event_bank_plus_spare=archive,active_bank_only=exact)
                    single=len(removed)==1
                    add(scopes["all_masks"],truth,refill,original,cheap)
                    add(scopes["refill_all_masks"],refill,truth,original,complete)
                    if single:
                        add(scopes["single"],truth,refill,original,cheap)
                        add(scopes["refill_single"],refill,truth,original,complete)
                        tid=trace+"/"+str(removed[0][0])
                        physical[tid]["exposures"]+=1
                        physical[tid]["top3_changes"]+=truth[2]!=original[2]
                        physical[tid]["refill_differences"]+=truth[2]!=refill[2]
                        trace_counts[trace]["single"]+=1
                        trace_counts[trace]["top3_changes"]+=truth[2]!=original[2]
                        trace_counts[trace]["hidden_backup_errors"]+=truth[2]!=cheap["revote_old_winners"][2]
                        kinds={"winner_backup":truth[2]!=cheap["revote_old_winners"][2],
                               "backfill":truth[2]!=refill[2],
                               "overlapping_support":bool(touched.intersection(p for e in rest for p in e[2])) and truth[2]!=cheap["drop_if_mentioned"][2]}
                        for label,valid in kinds.items():
                            if valid and label not in examples:
                                examples[label]=dict(trace=trace,step=step,source=source,removed=removed[0][0],
                                    active=active,spare=backup,original=original,withdrawn=truth,refill=refill,
                                    old_winner_vote=cheap["revote_old_winners"],drop_mentioned=cheap["drop_if_mentioned"])
                    key=(trace,source,tuple(e[0] for e in active),tuple(e[0] for e in backup),mask)
                    if key not in seen:
                        seen.add(key)
                        add(scopes["all_masks_unique"],truth,refill,original,cheap)
                        if single:
                            add(scopes["single_unique"],truth,refill,original,cheap)
        results[mode]=dict(cost=dict(cost),event_count_histogram=dict(hist),scopes=scopes,
                          physical_events=len(physical),physical_changing=sum(v["top3_changes"]>0 for v in physical.values()),
                          physical_refill_differences=sum(v["refill_differences"]>0 for v in physical.values()),
                          trajectories_with_events=len(trace_counts),trajectories_with_changes=sum(v["top3_changes"]>0 for v in trace_counts.values()),
                          per_event=dict(physical),by_trajectory=dict(trace_counts),examples=examples)
    store(folder/"results.json.gz",results,args.verify)
    for k,v in results.items():
        print(k,v["physical_events"],v["cost"],v["scopes"]["single"])

if __name__=="__main__":
    main()
