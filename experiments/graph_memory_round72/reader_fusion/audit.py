"""Check voting, held-out policy choice and inclusion of the common fallback."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
READER=HERE.parent/"reader"


def unpack(p):
    return json.loads(gzip.decompress(p.read_bytes()))


def main(verify):
    raw=unpack(READER/"packs.json.gz")["queries"]
    originals=unpack(READER/"per-target.json.gz")
    receipts={x["pack"]:x["digit"] for x in map(json.loads,(READER/"answers.jsonl").read_bytes().splitlines())}
    preds=unpack(HERE/"predictions.json.gz")["queries"]
    graded=unpack(HERE/"per-target.json.gz")
    out=Counter()
    for q,r in raw.items():
        labels=originals[q]["gold"]
        if not r["allowed"]:
            answer=r["native"][0]
            out["fixed_fallback"]+=1
        else:
            ids=[r["slots"][receipts[r["packs"][a]]-1] for a in ("text","recent","selected")]
            freq=Counter(ids)
            answer=min(ids,key=lambda x:(-freq[x],r["native"].index(x)))
            used=2 if ids[0]==ids[1] else 3
            assert len(preds[q]["used"])==used
            out["logical_decisions"]+=used
        assert answer==preds[q]["chosen"]==graded[q]["chosen"]["fusion"]
        assert (answer in labels)==(graded[q]["ranks"]["fusion"]==1)
        project=originals[q]["repo"]
        err={m:sum(r["arms"][m]["chosen"] not in r["gold"] for r in originals.values() if r["repo"]!=project)
             for m in ("text","recent","selected")}
        policy=min(err,key=err.get)
        assert policy==graded[q]["lopo_policy"] and graded[q]["chosen"]["lopo"]==originals[q]["arms"][policy]["chosen"]
        out["queries"]+=1
        out["same_as_recent"]+=answer==originals[q]["arms"]["recent"]["chosen"]
    encoded=(json.dumps(dict(out),sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"audit.json"
    if verify:
        assert file.read_bytes()==encoded
    else:
        file.write_bytes(encoded)
    print(dict(out))


if __name__=="__main__":
    main("--verify" in sys.argv)
