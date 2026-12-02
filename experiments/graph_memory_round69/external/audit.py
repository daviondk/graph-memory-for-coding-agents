"""Rebuild every query from a strict time-prefix, without using the online ranker."""
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent


def load(name):
    return json.loads(gzip.decompress((HERE/name).read_bytes()))


def unique(stream):
    return list(dict.fromkeys(stream))


def guarded(tail,base):
    if not tail or tail in base[:2]:
        return base.copy()
    return base[:2]+[tail]+[p for p in base[2:] if p!=tail]


def audit():
    logs=load("observations.json.gz")
    predictions=load("predictions.json.gz")
    labels=load("labels.json.gz")
    scored={(r["trace"],r["call"]):r for r in load("graded.json.gz")}
    info=Counter()
    for session,trace in logs.items():
        truth={c:path for c,path,_ in labels[session]}
        for prediction in predictions[session]:
            time=prediction["available_at"]
            visible=[e for e in trace["events"] if e[0]<time and e[1]!="ask"]
            mentions=[p for _,kind,data in reversed(visible)
                      for p in ([data] if kind=="read" else data)]
            base=unique(mentions)
            reads=[p for _,kind,p in visible if kind=="read"]
            searches=[p for _,kind,p in visible if kind=="search"]
            last=reads[-1] if reads else None
            trans=Counter(next_path for a,next_path in zip(reads,reads[1:]) if a==last)
            last_switch=next((target for s,target in reversed(list(zip(reads,reads[1:])))
                              if s==last and target!=s),None)
            associations=defaultdict(Fraction)
            active=None
            for _,kind,data in visible:
                if kind=="read":
                    active=data
                elif last and active==last:
                    for p in data:
                        associations[p]+=Fraction(1,len(data))
            counts=Counter(mentions)
            rank={"recency":base,"read_recency":unique(list(reversed(reads))+base),
                  "last_search":unique((searches[-1] if searches else [])+base),
                  "frequency":sorted(base,key=lambda p:-counts[p]),
                  "last_switch":guarded(last_switch,base)}
            joint={p:trans[p]+associations.get(p,0) for p in base}
            for name,weights in [("transition",trans),("association",associations),("graph",joint)]:
                options=[p for p in base[2:] if weights.get(p,0)>0]
                chosen=max(options,key=weights.get,default=None)
                rank[name]=guarded(chosen,base)
            info["queries"]+=1
            info["pool_empty"]+=not base
            info["pool_three_or_more"]+=len(base)>=3
            info["pool_four_or_more"]+=len(base)>=4
            info["last_read"]+=bool(last)
            info["positive_source_edge"]+=any(x>0 for x in joint.values())
            info["positive_after_two"]+=any(joint[p]>0 for p in base[2:])
            info["positive_after_three"]+=any(joint[p]>0 for p in base[3:])
            assert rank==prediction["ranks"], (session,time)
            current=truth[prediction["call"]]
            row=scored[session,prediction["call"]]
            assert row["kind"]==("censored" if current is None else "revisit" if current in reads else "novel")
            for method,r in rank.items():
                position=next((i+1 for i,p in enumerate(r) if p==current),None)
                assert position==row["rank"][method]
            info["checked_rankings"]+=len(rank)
    assert info["queries"]==len(scored)
    return dict(info)


if __name__=="__main__":
    result=audit()
    p=HERE/"audit.json"
    if "--verify" in sys.argv:
        assert json.loads(p.read_bytes())==result
    else:
        p.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(result)
