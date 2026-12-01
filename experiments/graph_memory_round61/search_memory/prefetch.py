"""Evaluate the next-action decision at every actual prefetch opportunity, without conditioning on a future open."""
from collections import Counter
from common import HERE,SEARCH,digest,read,write
from forecast import Memory
from score import paired

PIN="5d16a06883a3e1eddc9e152e5b902eabd1d9e2b28b17c6b2d378ea12519103a4"


def summarize(records):
    out={}
    for rule in ("display","reverse","mru","linear","uniform"):
        data=[r["measures"][rule] for r in records]
        a=sum(m[0] for m in data)
        b=sum(m[1] for m in data)
        slots=sum(m[2] for m in data)
        slots3=sum(m[3] for m in data)
        out[rule]=dict(top1=a,top3=b,slots1=slots,slots3=slots3,per_opportunity1=a/len(records) if records else None,
                       per_opportunity3=b/len(records) if records else None,per_slot3=b/slots3 if slots3 else None)
    return dict(n=len(records),issues=len({r["issue"] for r in records}),next_cross=sum(r["next_cross"] for r in records),metrics=out)


def build():
    assert digest(HERE/"PREFETCH_PROTOCOL.md")==PIN
    result=[]
    roster=Counter()
    for tr in read(HERE/"events.json.gz"):
        mem=Memory()
        events=tr["events"]
        for i,event in enumerate(events):
            mem.consume(event)
            if event[0] not in SEARCH:
                continue
            roster["searches"]+=1
            if mem.current is None:
                roster["no_window"]+=1
                continue
            pred=mem.predict()
            found=pred["search_only"]
            if not found:
                roster["no_alternative_returned"]+=1
                continue
            offer={"display":found,"reverse":list(reversed(found)),"mru":pred["mru"],"linear":pred["linear"]}
            # Only reveal the following action once opportunities and offers are fixed.
            next_event=events[i+1] if i+1<len(events) else ["end"]
            next_cross=next_event[0]=="open" and next_event[1]!=mem.current
            target=next_event[1] if next_cross else None
            measures={}
            ranks={}
            for name,ids in offer.items():
                rank=ids.index(target)+1 if target in ids else 0
                ranks[name]=rank
                measures[name]=[int(rank==1),int(0<rank<=3),min(1,len(ids)),min(3,len(ids))]
            measures["uniform"]=[int(target in found)/len(found),int(target in found)*min(3,len(found))/len(found),1,min(3,len(found))]
            result.append(dict(issue=tr["issue"],actor=tr["actor"],at=i,size=len(found),next_cross=next_cross,
                               rank=ranks,measures=measures))
    strata={"all":result,"singleton":[r for r in result if r["size"]==1],"several":[r for r in result if r["size"]>1]}
    for actor in {r["actor"] for r in result}:
        strata[actor]=[r for r in result if r["actor"]==actor]
    return {"prefetch-results.json":dict(roster=roster,strata={k:summarize(s) for k,s in strata.items()},
                                         paired=paired(result,"display","reverse")),
            "prefetch-items.json.gz":result}


if __name__=="__main__":
    write(build())
