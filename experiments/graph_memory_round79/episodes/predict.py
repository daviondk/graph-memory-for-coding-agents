"""Seal an output-only replay of repeated file predictions before loading evaluation labels."""
from collections import Counter
from pathlib import Path
import sys
import argparse

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"feedback/strong"))
from sets import previous,get,author_functions,RUN_SHA,SCORER_SHA

WINDOWS={"2020":[1,3,4,6,9,13,14,15,18],"2025":[0,1,3,6,12,14,17,18],
         "2026":[0,1,2,5,8,11,12,17,18]}
SYSTEMS=("codex","ds_nospawn")
KINDS=("SRC","PR_EXIST")


def make_inputs():
    runs=get("data/runs.json",RUN_SHA).json()["runs"]
    source=author_functions()["is_source"]
    records=[]
    for year,positions in WINDOWS.items():
        order=list(runs[year]["codex"][0]["instances"])
        assert len(order)==len(set(order))==19
        for system in SYSTEMS:
            repeats=runs[year][system]
            assert len(repeats)==3 and all(list(r["instances"])==order for r in repeats),(year,system)
        for pos in positions:
            tid=order[pos]
            assert tid.startswith("instance_ansible__ansible-")
            rows={}
            for system in SYSTEMS:
                inputs=[r["instances"][tid] for r in runs[year][system]]
                preds=[sorted(set(rec["pred"])) for rec in inputs]
                assert all(isinstance(p,str) for v in preds for p in v)
                rows[system]=dict(pred=preds,commit=[d.get("commit") for d in inputs],
                                  status=[r.get("status") for r in inputs])
            all_paths=set().union(*(set(v) for group in rows.values() for v in group["pred"]))
            records.append(dict(window=year,index=pos,id=tid,attempts=rows,
                                source={p:bool(source(p)) for p in sorted(all_paths)}))
    assert len(records)==len({r["id"] for r in records})==26
    return records


def aggregate(repeats):
    counts=Counter(p for paths in repeats for p in paths)
    masks={p:sum(1<<j for j,s in enumerate(repeats) if p in s) for p in sorted(counts)}
    stable={p for p,mask in masks.items() if mask.bit_count()>=2}
    supported=0
    for p in stable:supported|=masks[p]
    output={p for p,mask in masks.items() if mask&supported}
    ordinary=set.union(*repeats)
    # Independent reference reads the original sets, with pairwise intersection for each trial.
    connected=set()
    for i,paths in enumerate(repeats):
        if any(i!=j and paths&other for j,other in enumerate(repeats)):connected|=paths
    assert output==connected and stable<=(ordinary&output)
    single=sorted(ordinary-stable,key=previous.stable)
    budget_control=stable|set(single[:len(output-stable)])
    stopped=repeats[0]==repeats[1]
    result={"union":ordinary,"last":repeats[2],"majority":stable,"linked":output,
            "size_hash":budget_control,"early":repeats[0] if stopped else output}
    assert len(output)==len(budget_control)
    return dict(masks=masks,counts=dict(paths=len(masks),incidences=sum(counts.values()),retained=len(output),
                                        archive_only=len(ordinary-output),runs_early=2 if stopped else 3),
                arms={k:sorted(group) for k,group in result.items()})


def predict(verify):
    rows=previous.load(HERE/"inputs.json.gz") if verify else make_inputs()
    previous.save(HERE/"inputs.json.gz",rows,verify)
    forecasts=[]
    for row in rows:
        assert row["index"] in WINDOWS[row["window"]]
        for system in SYSTEMS:
            rec=row["attempts"][system]
            assert len(rec["pred"])==3
            for kind in KINDS:
                sets=[{p for p in paths if kind=="PR_EXIST" or row["source"][p]} for paths in rec["pred"]]
                forecasts.append(dict(window=row["window"],index=row["index"],id=row["id"],system=system,kind=kind,
                                      **aggregate(sets)))
    assert len(forecasts)==104
    previous.save(HERE/"predictions.json.gz",forecasts,verify)
    files=(HERE/"predict.py",HERE/"PROTOCOL_RU.md",HERE/"inputs.json.gz",HERE/"predictions.json.gz",
           HERE.parent/"feedback/strong/sets.py",HERE.parent/"feedback/forecast.py")
    seal=dict(run_sha256=RUN_SHA,scorer_sha256=SCORER_SHA,
              files={p.relative_to(previous.EXP).as_posix():previous.sha256(p.read_bytes()).hexdigest() for p in files})
    previous.save(HERE/"seal.json",seal,verify)
    print("Validated 26 unique tasks, 156 archived attempts, 104 outputs by system and target definition.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    predict(cli.parse_args().verify)
