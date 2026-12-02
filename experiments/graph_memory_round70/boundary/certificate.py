"""Resolve possible membership using the most favorable score margins, revisiting only ambiguous ties."""
from collections import Counter,defaultdict
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"pinned"))
from rank import base,ranking,weights


def classify(events,mandatory,k,collect=False):
    count=Counter()
    winners=set()
    if not k:
        return (winners,count) if collect else winners
    ws=weights(events)
    fixed,last=base(events,mandatory,ws)
    indices=defaultdict(list)
    last_pos={}
    for j,(_,paths) in enumerate(events):
        for pos,p in enumerate(paths):
            indices[p].append(j)
            last_pos[p]=pos
    for p,support in indices.items():
        j=support[-1]
        preceding=set(events[j][1][:last_pos[p]])
        scores=fixed.copy()
        for i in support:
            if not (mandatory>>i)&1:
                for q in events[i][1]:
                    scores[q]=scores.get(q,0)+ws[i]
        mark=scores[p]
        strict=tied_ahead=0
        for q,score in scores.items():
            strict+=score>mark
            if strict==k:
                break
            if score==mark and (q in preceding or last.get(q,(-1,0))[0]>j):
                tied_ahead+=1
        if strict>=k:
            count["impossible_by_score"]+=1
        elif strict+tied_ahead<k:
            winners.add(p)
            count["possible_at_latest"]+=1
        else:
            count["tie_at_boundary"]+=1
            floor=last.get(p,(-1,0))[0]
            options=mandatory
            for t in support[:-1]:
                options|=1<<t
                if t>=floor and p in ranking(events,options,k):
                    winners.add(p)
                    count["rescued_by_earlier_witness"]+=1
                    break
    return (winners,count) if collect else winners
