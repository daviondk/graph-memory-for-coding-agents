"""Exact source withdrawals using ordinary scores and latest-group comparisons."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from operators import layout, packed, first_crossing


def index(case,encode=False):
    events,_,_=case
    owner,scale=layout(*case)
    rows={}
    scores={}
    offset=0
    for i,(den,paths) in enumerate(events):
        offset+=len(paths)
        weight=scale//den
        j=owner[i]
        for pos,p in enumerate(paths):
            tag=offset-pos
            s,t=rows.setdefault(p,{}).get(j,(0,0))
            rows[p][j]=s+weight,tag
            scores[p]=(scores.get(p,(0,0))[0]+weight,tag)
    leader=max(scores,key=scores.get)
    if encode:
        codes={}
        for p,row in rows.items():
            entry={j:(s<<offset)+(1<<(t-1)) for j,(s,t) in row.items()}
            codes[p]=entry
        return leader,codes,{p:sum(row.values()) for p,row in codes.items()}
    return leader,rows,scores


def sparse_packed(case):
    leader,rows,totals=index(case,True)
    base=rows[leader]
    answers={}
    for p,rival in rows.items():
        if p!=leader:
            gains=[(v-rival.get(j,0),j) for j,v in base.items() if j>=0 and v>rival.get(j,0)]
            answers[p]=first_crossing(totals[p]-totals[leader],gains)
    return leader,answers


def sparse(case,stats=None):
    leader,rows,scores=index(case)
    base=rows[leader]
    answers={}
    for p,rival in rows.items():
        if p==leader:
            continue
        change=scores[p][0]-scores[leader][0]
        gains=[]
        for j,(s,t) in base.items():
            if j<0:
                continue
            v,rt=rival.get(j,(0,0))
            delta=s-v
            if delta>0 or (delta==0 and t>rt):
                gains.append((delta,t if t>rt else -rt,j))
        mask=0
        accepted=None
        for delta,_,j in sorted(gains,reverse=True):
            change+=delta
            mask|=1<<j
            if change>0:
                accepted=mask
                break
            if change==0:
                if stats is not None:
                    stats["retained_tag_comparisons"]+=1
                def latest(row):
                    return max((tag for g,(_,tag) in row.items() if g<0 or not mask & (1<<g)),default=0)
                if latest(rival)>latest(base):
                    accepted=mask
                    break
        answers[p]=accepted
    return leader,answers


PLANS={"Packed":packed,"Sparse":sparse,"SparsePacked":sparse_packed}
