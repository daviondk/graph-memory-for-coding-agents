"""Choose and calibrate the blinded implementation tests without opening previous model answers."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from fractions import Fraction

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
R56=EXP/"graph_memory_round56/solver"
PRIOR=EXP/"graph_memory_round58/solver/selection.json.gz"
sys.path.insert(0,str(R56))
import study
import isolation
sys.path.insert(0,str(EXP/"graph_memory_round63/path_control"))
from rank import similarity

PROTO="6110fd0f4fa224f31680ac71a5d4bd4fbad5cdce88cc7a8b489dac1f7d982666"


def read(p):
    p=Path(p)
    b=p.read_bytes()
    return json.loads(gzip.decompress(b) if p.suffix==".gz" else b)


def save(label,obj):
    p=HERE/label
    data=(json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(",",":") if p.suffix==".gz" else None,
                     indent=None if p.suffix==".gz" else 2)+"\n").encode()
    p.write_bytes(gzip.compress(data,mtime=0) if p.suffix==".gz" else data)


def filehash(p):
    return sha256(p.read_bytes()).hexdigest()


def key(q):
    return sha256(("R64-solver:"+q).encode()).hexdigest()


def candidates():
    source=read(R56/"candidates.json.gz")
    old=set().union(*(read(p).keys() for p in (R56/"selections.json.gz",R56/"extra-selections.json.gz",PRIOR)))
    return {q:r for q,r in source.items() if q not in old}, sorted(old)


def rank_signals(vals,positive):
    return [Fraction(1,9+sum(v>x for v in vals)) if positive(x) else 0 for x in vals]


def select_card(task,hist):
    latest={}
    for e in hist["episodes"]:
        address=(e["path"],e["address"])
        if address not in latest or latest[address]["i"]<e["i"]:
            latest[address]=e
    es=list(latest.values())
    counts=Counter()
    incident=[i for i,paths in enumerate(hist["files_touched"]) if task["path"] in paths][-8:]
    pairs={(e["i"],e["path"],e["address"]) for e in hist["episodes"] if e["i"] in incident and task["path"] in e["anchors"]}
    for index,path,address in pairs:
        counts[path,address]+=1
    text=rank_signals(study.score_query(es,task),bool)
    paths=rank_signals([similarity(task["path"],e["path"]) for e in es],any)
    graph=rank_signals([counts[e["path"],e["address"]] for e in es],bool)
    arms={}
    for method in ("base","graph"):
        def order(i):
            return -(text[i]+paths[i]+(graph[i] if method=="graph" else 0)),-es[i]["i"],es[i]["path"],es[i]["address"]
        i=min(range(len(es)),key=order)
        e=es[i]
        arms[method]={k:e[k] for k in ("path","address","text","sha","i")}
        arms[method]["cochange_count"]=counts[e["path"],e["address"]]
    return dict(task=task,arms=arms,incident_history=incident,address_count=len(es),
                changed=(arms["base"]["path"],arms["base"]["address"])!=(arms["graph"]["path"],arms["graph"]["address"]))


def design(calibration):
    data,old=candidates()
    history=read(R56/"history.json.gz")
    plans={}
    for q,r in data.items():
        ref=calibration[q+"|reference"]
        stub=calibration[q+"|stub"]
        if ref["passed"] and not stub["passed"] and ref["run"]==stub["run"]:
            plans[q]=select_card(r,history[r["repo"]])
    selected={}
    inventory={}
    for repo in study.SPECS:
        eligible=sorted((q for q in plans if plans[q]["task"]["repo"]==repo),key=key)
        changed=[q for q in eligible if plans[q]["changed"]]
        identical=[q for q in eligible if not plans[q]["changed"]]
        chosen=changed[:3]+identical[:2]
        chosen+=(q for q in eligible if q not in chosen)
        for q in chosen[:5]:
            selected[q]=plans[q]
        inventory[repo]=dict(previously_unselected=sum(t["repo"]==repo for t in data.values()),calibrated=len(eligible),
                             distinct_addresses=len(changed),identical_addresses=len(identical),chosen=chosen[:5])
    return selected,dict(previously_selected_union=len(old),calibrated_total=len(plans),candidate_total=len(data),projects=inventory,
                         ordered_execution=sorted(selected,key=key))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--recalibrate",action="store_true")
    args=cli.parse_args()
    assert filehash(HERE/"PROTOCOL_RU.md")==PROTO
    data,_=candidates()
    if args.recalibrate or not args.verify:
        jobs=[dict(id=q+"|"+k,repo=t["repo"],path=t["path"],name=t["name"],kind=k)
              for q,t in data.items() for k in ("reference","stub")]
        out=isolation.execute(jobs)
        if args.verify:
            assert read(HERE/"calibration.json.gz")==out
        else:
            save("calibration.json.gz",out)
    selected,inventory=design(read(HERE/"calibration.json.gz"))
    for name,obj in (("selected.json.gz",selected),("selection.json",inventory)):
        if args.verify:
            assert read(HERE/name)==obj
        else:
            save(name,obj)
    seal={n:filehash(HERE/n) for n in ("PROTOCOL_RU.md","design.py","calibration.json.gz","selected.json.gz","selection.json")}
    seal["inputs"]={f"{p.parent.parent.name}/{p.name}":filehash(p) for p in
                    (R56/"candidates.json.gz",R56/"history.json.gz",R56/"selections.json.gz",R56/"extra-selections.json.gz",PRIOR)}
    if args.verify:
        assert seal==read(HERE/"selection-seal.json")
    else:
        save("selection-seal.json",seal)
    print("Selected",len(selected),"eligible",inventory["calibrated_total"],"changed",sum(v["changed"] for v in selected.values()))
