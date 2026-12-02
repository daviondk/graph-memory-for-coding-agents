"""Independent backwards traversal and materialized-list oracle for every recorded prefix."""
from collections import Counter
from fractions import Fraction
from itertools import chain
import sys
from roster import HERE,ROUND,read,save,select

def uniq(seq):return list(dict.fromkeys(seq))

def fill(lists,standby):
    result=[]
    for names in lists:
        for p in list(names)+list(standby):
            if p not in result:
                result.append(p);break
    return result

def rebuild(history,typ):
    actions=[y for x,y in history if y]
    touch=uniq(p for t,p in reversed(actions));rd=uniq(p for t,p in reversed(actions) if t=="read")
    searches=[x for x,y in history if x]
    recent=next(iter(reversed(searches)),[])
    ever=uniq(p for x in reversed(searches) for p in x)
    unique_search=uniq(tuple(x) for x in searches)
    l=unique_search[-1] if unique_search else []
    scores=Counter();pos={}
    for item in unique_search:
        for j,p in enumerate(item):
            scores[p]+=Fraction(1,len(item));pos[p]=min(pos.get(p,j),j)
    vote=sorted(scores,key=lambda p:(-scores[p],pos[p],p))
    reserve=uniq([*touch,*l,*vote])
    rankings={"full":fill([rd,l,l] if typ=="read" else [touch]*3,reserve)}
    pools={"full":sorted(reserve)}
    sizes={}
    for k in (1,2,3,5):
        a,b,c=touch[:k],rd[:k],ever[:k];head=c[:min(k,len(recent))]
        reserve=uniq(a+head+c)
        selected=[b,head,head] if typ=="read" else [a,a,a]
        mode="k"+str(k)
        rankings[mode]=fill(selected,reserve);pools[mode]=sorted(set(chain(*selected,reserve)))
        sizes[str(k)]=[len(a),len(b),len(c),len(head)]
        if k==3:
            rankings["untyped"]=fill([a,a,head],reserve);pools["untyped"]=sorted(reserve)
            rankings["touch"]=a;pools["touch"]=sorted(a)
            rankings["search"]=c;pools["search"]=sorted(c)
    timeline=[]
    for x,y in reversed(history):
        if y:timeline.append(y[1])
        timeline.extend(x)
    recency=uniq(timeline)[:9];rankings["lru9"]=recency[:3];pools["lru9"]=sorted(recency)
    return dict(pred=rankings,pools=pools),sizes,len(recency),len(actions)+sum(len(x) for x in unique_search)

def main(verify):
    f=read(HERE/"forecasts.json.gz");sources=read(HERE/"sources.json.gz");all_labels=read(HERE/"observed-actions.json.gz");cohort=read(HERE/"roster.json.gz")
    assert select()==cohort;counts=Counter();scored=read(HERE/"per-action.json.gz");by={(r["id"],r["node"]):r for r in scored}
    for s in sources:
        q=s["id"];nodes={n["id"]:n for n in s["nodes"]};lab=all_labels[q]
        for r in f[q]["forecasts"]:
            i=r["node"];ancestor=[];j=nodes[i]["parent"]
            while j is not None:
                assert j in nodes and j!=i and j not in ancestor
                ancestor.append(j);j=nodes[j]["parent"]
            history=[(nodes[z]["fs"],lab.get(str(z))) for z in reversed(ancestor)]
            for typ in ("read","edit"):
                orders,sz,lru,raw=rebuild(history,typ)
                assert r["by_type"][typ]==orders and r["sizes"]==sz and (r["lru"],r["raw"])==(lru,raw),(q,i,typ)
                counts["forecast_modes"]+=len(orders["pred"]);counts["past_prefix_types"]+=1
                if str(i) in lab and lab[str(i)][0]==typ:
                    target=lab[str(i)][1];row=by[q,i]
                    assert row["ranks"]=={m:(o.index(target)+1 if target in o else 0) for m,o in orders["pred"].items()}
                    assert row["covered"]=={m:target in o for m,o in orders["pools"].items()}
                    counts["scored"]+=1
            counts["states"]+=1
        counts["tasks"]+=1
    assert counts["scored"]==len(scored)
    methods=sorted(scored[0]["ranks"])
    counts["maximum_k3_references"]=max(sum(r["sizes"]["3"][:3]) for f0 in f.values() for r in f0["forecasts"])
    results=read(HERE/"results.json")
    for m in methods:assert results["full"]["metrics"][m]["hit3"]==sum(bool(r["ranks"][m]) for r in scored)
    save(HERE/"audit.json",dict(counts),verify);print(dict(counts))

if __name__=="__main__":main("--verify" in sys.argv)
