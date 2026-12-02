from collections import Counter
import sys
from choose import HERE,ROUND,read,save
from policy import EMPTY,transition,issue

def unique(seq):return list(dict.fromkeys(seq))

def check(source,events,decisions,tally):
    # Direct backwards scan of observed events, including actions of earlier nodes only.
    old=events[::-1]; touches=unique(y[1] for x,y in old if y)[:3]; rd=unique(y[1] for x,y in old if y and y[0]=="read")[:3]
    rows=[x for x,y in old if x]; S=unique(p for x in rows for p in x)[:3]; last=(rows[0] if rows else [])[:3]
    allrecent=unique(p for xs,y in old for p in (([y[1]] if y else [])+xs))
    l=allrecent[0] if allrecent else None
    assert l==decisions["leader"] and decisions["refs"]==len(touches)+len(rd)+len(S)<=9 and len(last)==decisions["c"]
    origin=next((bool(y) for x,y in old if x or y),False);assert origin==decisions["source_bit"]
    for typ,forecast in decisions["modes"].items():
        slots=(rd,last,last) if typ=="read" else (touches,touches,touches)
        backup=unique(touches+last+S);plain=[]
        for slot in slots:
            nxt=next((p for p in list(slot)+backup if p not in plain),None)
            if nxt is not None:plain.append(nxt)
        assert plain==forecast["typed"] and allrecent[:3]==forecast["lru"]
        target=sorted(plain,key=lambda p:p!=l)
        assert target==forecast["promoted"] and set(target)==set(plain)
        tally["type_forecasts"]+=1
    tally["prefixes"]+=1

def main(verify):
    preds=read(HERE/"predictions.json.gz");stats={}
    for tag in ("moat61","moat71","codestory"):
        counts=Counter()
        if tag=="codestory":
            sources=read(HERE/"sources.json.gz");ys={q:{(j,i):(k,p) for j,i,k,p in a} for q,a in read(HERE/"actions.json.gz").items()}
            sections=sum(len(s["sections"]) for s in sources);aligned=sum(x["align"] for s in sources for x in s["sections"])
            counts.update(dict(sections=sections,aligned=aligned))
            for s in sources:
                q=s["id"];ns=[{n["id"]:n for n in z["nodes"]} for z in s["sections"]]
                for f in preds[tag][q]:
                    j=f["section"];i=f["node"];anc=[];p=ns[j][i]["parent"]
                    while p is not None:
                        assert p!=i and p not in anc
                        anc.append(p);p=ns[j][p]["parent"]
                    hist=[(ns[j][v]["fs"],ys[q].get((j,v))) for v in reversed(anc)]
                    check(tag,hist,f,counts)
        else:
            sub,obs,targets=("actions","observations.json.gz","closed-labels.json.gz") if tag=="moat71" else ("registers","sources.json.gz","observed-actions.json.gz")
            ys=read(ROUND/sub/targets)
            for s in read(ROUND/sub/obs):
                q=s["id"];ns={n["id"]:n for n in s["nodes"]}
                for f in preds[tag][q]:
                    i=f["node"];parents=[];p=ns[i]["parent"]
                    while p is not None:
                        assert p!=i and p not in parents
                        parents.append(p);p=ns[p]["parent"]
                    hist=[(ns[j]["fs"],ys[q].get(str(j))) for j in reversed(parents)]
                    check(tag,hist,f,counts)
        stats[tag]=dict(counts)
    # Construct two indistinguishable T/R/S/c states requiring a different first item on a read.
    a=transition(transition(EMPTY,[2],None),[],("read",1));b=transition(transition(EMPTY,[],("read",1)),[2],None)
    assert a[:4]==b[:4] and a[4]!=b[4]
    assert issue(a,"read")[1]==[1,2] and issue(b,"read")[1]==[2,1]
    out=dict(panels=stats,lower_bound=dict(T=[1],R=[1],S=[2],c=1,action_last=[1,2],search_last=[2,1]))
    actual=read(HERE/"results.json")
    for tag in preds:assert actual[tag]["paired"]["typed"]["h3"]["win"]==actual[tag]["paired"]["typed"]["h3"]["loss"]==0
    save(HERE/"audit.json",out,verify);print(out)

if __name__=="__main__":main("--verify" in sys.argv)
