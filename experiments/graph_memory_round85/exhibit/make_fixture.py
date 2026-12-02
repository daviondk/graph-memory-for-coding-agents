"""Select the lexicographically first qualifying archived session; verify all per-arm totals."""
import argparse
import json
import sys

from engine import HERE, PLANS, replay
sys.path.insert(0,str(HERE.parent/"transfer"))
from transfer_io import read, sessions, require


def verified(sid,task,project,records,events,marks):
    origin = read(HERE.parent/"placement"/"task_metrics.json.gz")["Spring0/"+sid]
    intern = read(HERE.parent/"controls"/"task_metrics.json.gz")["Spring0/"+sid]["InternPool"]
    hybrid = read(HERE.parent/"hybrid"/"task_metrics.json.gz")["Spring0/"+sid]["methods"]["HybridLRU"]
    totals = {}
    for name in PLANS:
        views = [e["plans"][name] for e in events]
        totals[name] = dict(sql=sum(r["selects"] for r in views),rows=sum(len(r["returned"]) for r in views),
                            blob=sum(r["blob"] for r in views),exchange=sum(r["exchange"] for r in views))
        reference = hybrid if name=="HybridLRU" else intern if name=="InternPool" else origin["arms"][name]
        require(all(reference.get(k,0)==v for k,v in totals[name].items()),"study mismatch")
    require(len(events)==origin["queries"] and sum(len(r["answer"]) for r in events)==origin["answer_rows"],
            "study answer census")
    return dict(revision="ed7fa382d5a6bbdd1524a0fde184f76fc88982e8",panel="Spring0",
                sid=sid,task=task,project=project,**marks,
                records=records,study_totals=totals,study_answers=origin["answer_rows"])


def find():
    for run,sid,task,project,new,records in sessions():
        if run!="0" or not new:
            continue
        events = replay(records)
        for i,event in enumerate(events):
            previous = events[:i]
            plans = event["plans"]
            if not (plans["PlusBoth"]["selects"]==0 and plans["QueryMemo"]["returned"]):
                continue
            if any(r["q"]==event["q"] for r in previous):
                continue
            wide = {row["source"] for row in event["answer"] if len(row["words"])>4}
            earlier = next((r for r in reversed(previous)
                           if any(row["source"] in wide for row in r["answer"])),None)
            if earlier is None:
                continue
            return verified(sid,task,project,records,events,dict(focus=event["step"],earlier=earlier["step"]))
    raise ValueError("no qualifying fixture")


def contrast():
    matches=[]
    for run,sid,task,project,new,records in sessions():
        if run!="0" or not new:
            continue
        es=replay(records)
        dictionary,sketch=[],[]
        for e in es:
            if not e["answer"]:
                continue
            plus,raw,intern=(e["plans"][p] for p in ("PlusBoth","RawPool","InternPool"))
            if plus["selects"] and raw["selects"] and not intern["selects"] and intern["before"]["encoding"]=="dictionary":
                dictionary.append(e["step"])
            if not plus["selects"] and intern["selects"]:
                sketch.append(e["step"])
        if dictionary and sketch:
            marks=dict(dictionary=dictionary[0],sketch=sketch[0])
            matches.append(((len(records),len(es),sid),verified(sid,task,project,records,es,marks)))
    return min(matches,key=lambda item:item[0])[1]


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    for name,data in [("fixture.json",find()),("contrast.json",contrast())]:
        text=json.dumps(data,sort_keys=True,separators=(",",":"))+"\n"
        if args.verify:
            require((HERE/name).read_text(encoding="utf-8")==text,"archive fixture mismatch")
        else:
            (HERE/name).write_text(text,encoding="utf-8",newline="\n")
        print("Selected",name,data["sid"])
