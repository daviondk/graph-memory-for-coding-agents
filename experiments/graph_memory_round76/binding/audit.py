"""Independent check of graph provenance, response-to-file mapping and pooled scores."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def audit():
    source={r["id"]:r for r in read(EXP/"graph_memory_round75/withdraw/snapshots.json.gz")}
    controls={r["id"]:r for r in read(EXP/"graph_memory_round74/official/predictions.json.gz")["rows"]}
    observed={r["id"]:r["gold"] for r in read(EXP/"graph_memory_round74/official/observed.json.gz")}
    choices=read(HERE/"decisions.json.gz")
    calls=read(HERE/"calls.json.gz")
    inputs=read(HERE/"inputs.json.gz")
    grades=json.loads((HERE/"results.json").read_bytes())
    totals=Counter()
    counts=Counter()
    used=set()
    for r in inputs:
        iid=r["id"]
        menu=r["base"]
        truth=observed[iid]
        assert menu==controls[iid]["arms"]["mix_fifo"]
        assert set(menu)==set(r["order"]["A"])==set(r["cards"])
        assert r["order"]["B"]==r["order"]["A"][::-1]
        if menu:
            snap=source[iid]
            addresses=set(menu)
            assert all(pr<int(iid.rsplit("-",1)[1]) for pr,_,_ in snap["events"])
            for p in menu:
                pos=snap["paths"].index(p)
                history=sorted((e for e in snap["events"] if pos in e[2]),key=lambda e:e[0],reverse=True)[:2]
                best=None
                for event in history:
                    pr,(num,den),indices=event
                    if {snap["paths"][i] for i in indices} & addresses != {p}: continue
                    if best is None or num*best[1][1]>best[1][0]*den:best=event
                card=r["cards"][p]
                assert (card is None)==(best is None)
                if card:
                    assert (card["pr"],card["score"])==(best[0],best[1])
                    counts["source_edges"]+=1
        totals["base"]+=int(bool(menu) and menu[0] in truth)
        for side,ordered in r["order"].items():
            size=set()
            for m,reply in choices[iid][side].items():
                uid=reply["call"]
                if len(menu)<=1:
                    assert uid is None
                    expected=next(iter(menu),None)
                else:
                    call=calls[uid]
                    used.add(uid)
                    assert call["token_sha"]==uid and call["n_input"]>=reply["unpadded"]
                    size.add(call["n_input"])
                    t=call["text"]
                    expected=ordered[int(t)-1] if t in set(map(str,range(1,len(menu)+1))) else None
                    counts["mapped_decisions"]+=1
                assert reply["file"]==expected
                totals[side+"_"+m]+=int(expected in truth)
            assert len(size)<=1
    assert used==set(calls) and dict(totals)==grades["hit1"]
    counts.update(assignments=len(inputs),distinct_calls=len(used))
    return counts


if __name__=="__main__":
    data=audit()
    raw=(json.dumps(data,sort_keys=True,indent=2)+"\n").encode()
    if "--verify" in sys.argv:assert (HERE/"audit.json").read_bytes()==raw
    else:(HERE/"audit.json").write_bytes(raw)
    print(dict(data))
