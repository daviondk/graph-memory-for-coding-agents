"""Compare joint and independent withdrawals with exactly matched frozen events."""
from collections import Counter, defaultdict
from pathlib import Path
import sys

from project import HERE, load, store
sys.path.insert(0,str(HERE.parent/"groups"))
from study import examine


def masks(labels):
    partitions={}
    for j,key in enumerate(labels):
        partitions[key]=partitions.get(key,0)|(1<<j)
    keys=list(partitions)
    return list(partitions.values()),1<<keys.index(labels[-1])


def measure(verify):
    previous=HERE.parent/"external"
    bank,roster=load(previous/"events.json.gz"),load(previous/"roster.json.gz")
    group=load(HERE/"ids.json.gz")
    rows={}
    result={}
    for run in (0,1):
        sids=[sid for sid in sorted(bank) if roster[sid]["archive_run"]==run]
        for policy in ("native","burst"):
            totals=Counter()
            parties=defaultdict(set)
            sizes=Counter()
            bounds=defaultdict(Counter)
            selected={}
            for sid in sids:
                seq,labels=bank[sid],group[sid][policy]
                if labels is None:
                    continue
                assert len(labels)==len(seq)
                totals["included_trajectories"]+=1
                sizes.update(Counter(labels).values())
                selected[sid]=[]
                for right in range(len(seq)):
                    left=max(0,right+1-16)
                    m,fixed=masks(labels[left:right+1])
                    events=[(d,paths) for _,d,paths in seq[left:right+1]]
                    found,_,_=examine(events,m,fixed,3)
                    selected[sid].append(dict(blocks=m,required=fixed,counts=dict(found)))
                    totals.update(found)
                    for target in ("informative_windows","windows_set_changed","best_changed","worst_changed"):
                        if found[target]:
                            for axis in ("task","project"):
                                parties[(target,axis)].add(roster[sid][axis])
                    for key in ("best_changed","worst_changed","lost_possible","new_guarantees"):
                        bounds["windows"][key]+=bool(found[key])
            result[f"{run}/{policy}"]=dict(counts=dict(totals),members_per_full_group=dict(sizes),
                   unit_counts={a+"_"+b:len(xs) for (a,b),xs in parties.items()},endpoint_counts=dict(bounds["windows"]))
            rows[f"{run}/{policy}"]=selected
    store("windows.json.gz",rows,verify)
    store("results.json",result,verify)
    for k,v in result.items():
        print(k,v)


if __name__=="__main__":
    measure("--verify" in sys.argv)
