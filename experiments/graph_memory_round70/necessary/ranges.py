"""Exact attainable extremal ranks and a witness for each extremum under partial retraction."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"pinned"))
from rank import ranking


def bounds(events,mandatory):
    supports={}
    for j,(_,paths) in enumerate(events):
        for p in paths:
            supports[p]=supports.get(p,0)|(1<<j)
    all_events=(1<<len(events))-1
    nfiles=len(supports)
    tables={}
    def place(mask,p):
        if mask not in tables:
            tables[mask]={q:i for i,q in enumerate(ranking(events,mask,nfiles),1)}
        return tables[mask][p]
    answer={}
    for p,support in supports.items():
        fixed_support=mandatory&support
        floor=fixed_support.bit_length()-1
        unfavorable=mandatory|(all_events^support)
        best=nfiles+1
        worst=0
        for j in range(max(0,floor),len(events)):
            flag=1<<j
            if not flag&support:
                continue
            mask=mandatory|(support & ((flag<<1)-1))
            rank=place(mask,p)
            if rank<best:
                best,best_at=rank,mask
            mask=unfavorable|flag
            rank=place(mask,p)
            if rank>worst:
                worst,worst_at=rank,mask
        answer[p]=dict(low=best,high=worst,best_mask=best_at,worst_mask=worst_at,can_be_absent=not fixed_support,
                       single_adverse_rank=place(unfavorable,p) if fixed_support else None)
    return answer
