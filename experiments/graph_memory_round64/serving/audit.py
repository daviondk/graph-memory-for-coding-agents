"""Reconcile per-request charge and output receipts without importing the SQL service."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
D=HERE.parent/"dispatch"


def read(f):
    b=f.read_bytes()
    return json.loads(gzip.decompress(b) if f.suffix==".gz" else b)


def pack(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":")).encode()


def audit():
    raw=read(HERE/"calls.json.gz")
    report=read(HERE/"results.json")
    old=read(D/"sql-operations.json.gz")
    receipt_count=0
    exceptions={}
    out={}
    for pool,receipts in raw["pools"].items():
        source=read(D/(pool+"-inputs.json.gz"))
        assert set(receipts)==set(source)==set(old["runs"][pool]) and len(source)==345
        diffs,passing=Counter(),Counter()
        for q,row in source.items():
            r=receipts[q]
            a=row["anchors"]
            c=[p for p in row["paths"] if p not in set(a)]
            counts=Counter()
            for group in row["events"]:
                for observation in group:
                    names=[row["paths"][i] for i in observation[2]]
                    assert not (set(names)&set(a))
                    counts.update(names)
            assert sha256(pack(sorted(counts.items()))).hexdigest()==r["out_hash"]
            assert (len(counts),sum(counts.values()),len(a),len(c))==(r["positive"],r["weight"],r["anchor_count"],r["eligible_count"])
            for arm,receipt in r["arms"].items():
                receipt_count+=1
                cost=receipt["total"]
                for key in cost:
                    assert cost[key]==sum(v[key] for v in receipt["phases"].values())
                skip=arm.endswith("lazy") and not (a and c)
                params=len(pack(a))+len(pack(c)) if "json" in arm or "batch" in arm else sum(len(p.encode()) for p in a+c)
                assert cost["param_bytes"]==(0 if skip else params)
                assert cost["json_bytes"]==(cost["param_bytes"] if "json" in arm or "batch" in arm else 0)
                if skip:
                    assert all(v==0 for v in cost.values())
                elif arm.startswith(("bind","json")):
                    assert cost["rows"]==len(counts) and cost["statements"]==1
                elif arm=="temp-batch-lazy":
                    assert cost["rows"]==len(counts) and cost["statements"]==5
            old_q=old["runs"][pool][q]
            orig=old_q["setup"]["steps"]+old_q["arms"]["candidate"].get("steps",0)
            diffs[r["arms"]["temp-eager"]["total"]["steps"]-orig]+=1
            json_steps=r["arms"]["json-lazy"]["total"]["steps"]
            for other in ("temp-lazy","bind-lazy","temp-batch-lazy"):
                delta=r["arms"][other]["total"]["steps"]-json_steps
                passing[other, (delta>0)-(delta<0)]+=1
                if other=="temp-lazy" and delta<0:
                    exceptions[pool]={"case":q,"repo":row["repo"],"kind":row["kind"],
                                      "anchors":len(a),"eligible":len(c),"positive":len(counts),"extra_steps":-delta}
        out[pool]={"legacy_delta_frequency":dict(sorted(diffs.items())),
                   "json_vs":{m:{"fewer":passing[m,1],"equal":passing[m,0],"more":passing[m,-1]}
                              for m in ("temp-lazy","bind-lazy","temp-batch-lazy")}}
        for arm,group in report["pools"][pool]["groups"]["all"].items():
            for kind,total in group["total"].items():
                assert sum(r["arms"][arm]["total"][kind] for r in receipts.values())==total
    assert receipt_count==2*345*6
    return dict(checked_receipts=receipt_count,pools=out,exceptions=exceptions)


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    facts=audit()
    to=HERE/"audit.json"
    if args.verify:
        assert json.loads(json.dumps(facts))==read(to)
    else:
        to.write_bytes((json.dumps(facts,indent=2,sort_keys=True)+"\n").encode())
    print(facts["checked_receipts"],"reconciled")
