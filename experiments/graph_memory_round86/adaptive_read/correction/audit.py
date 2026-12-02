"""Independently join by interval and re-rank the five methods using available exact Read receipts."""
from collections import Counter
from fractions import Fraction
from pathlib import Path
import gzip
import json

HERE=Path(__file__).resolve().parent


def read(name):
    p=HERE/name
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())


def ranks(history,opened):
    search=list(dict.fromkeys(f for _,row in reversed(history) for f in row))
    recent=list(dict.fromkeys(reversed(opened)))
    pool=list(dict.fromkeys(search+recent))
    sr={f:i for i,f in enumerate(search,1)}
    rr={f:i for i,f in enumerate(recent,1)}
    def key(f):
        score=(Fraction(1,10+sr[f]) if f in sr else 0)+(Fraction(1,10+rr[f]) if f in rr else 0)
        return -score,sr.get(f,float("inf")),rr.get(f,float("inf"))
    blend=sorted(pool,key=key)[:5]
    head=blend[:4]
    reserve=next((x for x in search if x not in head and x not in rr and x not in history[-1][1]),None)
    return dict(Search=search[:5],Read=recent[:5],Blend=blend,Latest=history[-1][1][:5],
                Reserve=head+[reserve] if reserve is not None else blend)


def main():
    raw=read("native.json.gz")
    rejected=read("other_starts.json.gz")
    assignment=read("assignments.json.gz")
    tasks=read("task_metrics.json.gz")
    assert set(raw)==set(rejected)==set(assignment)==set(tasks)
    total=Counter()
    for sid,(searches,opens) in raw.items():
        stamps=[t for t,row in searches]
        starts=[start for start,end,file in opens]
        assert len(set(stamps)|set(starts))==len(stamps)+len(starts)
        assert not {s for s,e in rejected[sid]} & set(starts)
        assigned={s:i for s,e,old,i in assignment[sid]}
        counters=Counter()
        for i,row in enumerate(searches):
            t=row[0]
            stop=stamps[i+1] if i+1<len(stamps) else float("inf")
            within=[(s,e,f) for s,e,f in opens if t<s<stop]
            assert all(assigned[s]==i for s,e,f in within)
            counters["opens"]+=len(within)
            if within:
                counters["targets"]+=1
                q=within[0][2]
                visible=[f for s,e,f in opens if stamps[0]<s and e<t]
                for m,files in ranks(searches[:i+1],visible).items():
                    counters[m]+=(q in files)
        after=counters.pop("opens",0)
        ref=tasks[sid]["layers"]["native"]
        for m in ("targets","Search","Read","Blend","Latest","Reserve"):
            assert counters[m]==ref.get(m,0)
        assert after==tasks[sid]["counts"].get("native_reads",0)
        total.update(counters)
        total["opens"]+=after
    print(len(tasks),"sessions,",total["opens"],"eligible Read starts,",total["targets"],"first Read labels verified.")


if __name__=="__main__":
    main()
