"""Secondary, prospective-opportunity denominator applied to the disjoint panel."""
import argparse
from collections import Counter
from bind import HERE,digest,read,encode
from common import SEARCH
from forecast import Memory
from coldstart import summarize, PIN as COLD
from prefetch import PIN as WARM


def run():
    base=HERE.parent/"search_memory"
    assert digest(base/"PREFETCH_PROTOCOL.md")==WARM and digest(base/"COLDSTART_PROTOCOL.md")==COLD
    groups={"cold":[],"warm":[]}
    for t in read(HERE/"events.json.gz"):
        mem=Memory()
        evs=t["events"]
        for i,event in enumerate(evs):
            mem.consume(event)
            if event[0] not in SEARCH:
                continue
            group="cold" if mem.current is None else "warm"
            offered=mem.predict()["search_only"]
            following=evs[i+1] if i+1<len(evs) else ["end"]
            opened=following[0]=="open" and following[1]!=mem.current
            rank=offered.index(following[1])+1 if opened and following[1] in offered else 0
            groups[group].append(dict(issue=t["issue"],actor=t["actor"],at=i,size=len(offered),opened=opened,rank=rank))
    metrics={}
    for name,rows in groups.items():
        eligible=[r for r in rows if r["size"]]
        panels={"all":rows,"eligible":eligible,"singleton":[r for r in eligible if r["size"]==1],"several":[r for r in eligible if r["size"]>1]}
        metrics[name]={p:summarize(x) for p,x in panels.items()}
    return {"opportunity-items.json.gz":groups,"opportunity-results.json":metrics}


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify",action="store_true")
    args=ap.parse_args()
    outputs=run()
    for name,value in outputs.items():
        if args.verify:
            assert read(HERE/name)==value
        else:
            (HERE/name).write_bytes(encode(name,value))
    print({k:v["eligible"] for k,v in outputs["opportunity-results.json"].items()})
