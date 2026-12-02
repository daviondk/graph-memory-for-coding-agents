"""Compose already frozen decisions using only shortlist order, card order and digit receipts."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
READER=HERE.parent/"reader"


def load(f):
    b=f.read_bytes()
    return json.loads(gzip.decompress(b) if f.suffix==".gz" else b)


def save(f,value,verify):
    raw=(json.dumps(value,sort_keys=True,indent=None if f.suffix==".gz" else 2)+"\n").encode()
    if verify:
        assert (gzip.decompress(f.read_bytes()) if f.suffix==".gz" else f.read_bytes())==raw
    else:
        f.write_bytes(gzip.compress(raw,mtime=0) if f.suffix==".gz" else raw)


def main(verify):
    seal=load(READER/"output-seal.json")
    assert all(hashlib.sha256((READER/x).read_bytes()).hexdigest()==v for x,v in seal.items())
    plan=load(READER/"packs.json.gz")
    receipts={x["pack"]:x for x in map(json.loads,(READER/"answers.jsonl").read_bytes().splitlines())}
    result={}
    calls=set()
    stats=Counter()
    for q,r in plan["queries"].items():
        if not r["allowed"]:
            result[q]=dict(chosen=r["native"][0],branch="fallback",used=[])
            continue
        def choose(m):
            d=receipts[r["packs"][m]]["digit"]
            return r["slots"][d-1] if d else r["native"][0]
        used=[r["packs"]["text"],r["packs"]["recent"]]
        a,b=choose("text"),choose("recent")
        if a==b:
            chosen,branch=a,"agreement"
        else:
            c=choose("selected")
            used.append(r["packs"]["selected"])
            if c in (a,b):
                chosen,branch=c,"two_of_three"
            else:
                chosen,branch=next(x for x in r["native"] if x in (a,b,c)),"native_breaks_tie"
        calls.update(used)
        stats[branch]+=1
        stats["logical_calls"]+=len(used)
        result[q]=dict(chosen=chosen,branch=branch,used=used)
    stats["physical_calls"]=len(calls)
    stats["input_tokens"]=sum(receipts[x]["input_tokens"] for x in sorted(calls))
    stats["output_tokens"]=sum(receipts[x].get("output_tokens",0) for x in sorted(calls))
    out=dict(answers_sha=seal["answers.jsonl"],queries=result,resources=dict(stats),
             archived_elapsed_s=sum(receipts[x].get("elapsed_s",0) for x in sorted(calls)))
    save(HERE/"predictions.json.gz",out,verify)
    print(dict(stats))


if __name__=="__main__":
    main("--verify" in sys.argv)
