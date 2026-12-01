"""Descriptive prefetch before a trace's first valid editor window; candidate IDs only."""
from common import HERE, SEARCH, digest, read, write

PIN="e1ccba9238f1203fba93c2e7bb3f113c98513583561a5e3423c4392441d493f2"


def summarize(rows):
    return dict(n=len(rows),issues=len({r["issue"] for r in rows}),next_opens=sum(r["opened"] for r in rows),
                available=sum(r["rank"]>0 for r in rows),slots1=sum(r["size"]>0 for r in rows),
                slots3=sum(min(r["size"],3) for r in rows),
                top1=sum(r["rank"]==1 for r in rows),top3=sum(0<r["rank"]<=3 for r in rows),
                reverse1=sum(r["rank"]>0 and r["rank"]==r["size"] for r in rows),
                reverse3=sum(r["rank"]>0 and r["rank"]>r["size"]-3 for r in rows),
                uniform1=sum(1/r["size"] for r in rows if r["rank"]>0),
                uniform3=sum(min(3,r["size"])/r["size"] for r in rows if r["rank"]>0),
                abstain1=0,abstain3=0)


def build():
    assert digest(HERE/"COLDSTART_PROTOCOL.md")==PIN
    rows=[]
    for tr in read(HERE/"events.json.gz"):
        events=tr["events"]
        for i,event in enumerate(events):
            if event[0] in ("open","window"):
                break
            if event[0] not in SEARCH:
                continue
            offer=event[1]
            next_step=events[i+1] if i+1<len(events) else ["end"]
            opened=next_step[0]=="open"
            rank=offer.index(next_step[1])+1 if opened and next_step[1] in offer else 0
            rows.append(dict(issue=tr["issue"],actor=tr["actor"],at=i,size=len(offer),opened=opened,rank=rank))
    eligible=[r for r in rows if r["size"]]
    panels={"all":rows,"eligible":eligible,"singleton":[r for r in eligible if r["size"]==1],
            "several":[r for r in eligible if r["size"]>1]}
    for actor in {r["actor"] for r in rows}:
        panels[actor]=[r for r in eligible if r["actor"]==actor]
    return {"coldstart-results.json":{k:summarize(s) for k,s in panels.items()},"coldstart-items.json.gz":rows}


if __name__=="__main__":
    write(build())
