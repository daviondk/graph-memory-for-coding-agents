"""Audit exposure and edit locality against independently archived post-hoc changed spans."""
from collections import Counter
import argparse
import json
from intervention import ARMS, BASE, HERE, persist, read


def measure():
    calls=read(HERE/"calls.json.gz")
    info=read(HERE/"proposals.json.gz")
    reference=read(BASE/"diagnostics.json.gz")
    native=read(HERE/"native.json.gz")
    rows={}
    total={a:Counter() for a in ARMS}
    for task,r in info.items():
        changes=reference[task]["changed_spans"]
        changed={p:{line for op in edits for line in op["base"]} for p,edits in changes.items()}
        assert set(changed)==set(native[task]["author_paths"])
        anchor=r["evidence"]["anchor"]
        def overlap(k):
            return bool(set(r["windows"][k]) & changed.get(k.split(":")[0],set()))
        rows[task]={}
        for a,v in r["arms"].items():
            visible=overlap(v["second"])
            patches=[(e[0],set(range(e[1],e[2]+1))) for e in v["edits"]]
            exact=any(lines & changed.get(p,set()) for p,lines in patches)
            if v["status"]=="valid":
                reply=json.loads(calls[v["prompt"]]["reply"])
                mapped=[]
                for letter,lo,hi,text in reply:
                    k=v["windows"]["AB".index(letter)]
                    assert set(range(lo,hi+1))<=set(r["windows"][k])
                    mapped.append([k.split(":")[0],lo,hi,text])
                assert mapped==v["edits"]
            else:
                assert not v["edits"]
            rec=dict(anchor=int(overlap(anchor)),other=int(visible),other_only=int(visible and not overlap(anchor)),
                     visible=int(visible or overlap(anchor)),edit=int(exact),valid=int(v["status"]=="valid"))
            rows[task][a]=rec
            total[a].update(rec)
    return dict(tasks=rows,total=total)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect",action="store_true")
    args=cli.parse_args()
    measured=measure()
    path=HERE/"exposure.json"
    if args.collect: persist(path,measured)
    assert read(path)==measured
    print(measured["total"])
