"""Reconcile the frozen search projection with explicit parentage and callback serialization."""
from collections import Counter
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys

import requests

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
sys.path.insert(0,str(HERE.parent/"external"))
import extract

FIELDS=("parent_message_id","assistant_message_id","turn_id","batch_id")
BOUNDARY={"assistant_message","assistant_analysis","final_message","prompt","agent_step"}


def load(p):
    p=Path(p)
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())


def store(name,obj,verify):
    raw=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    p=HERE/name
    if verify:
        assert load(p)==json.loads(raw),p
    else:
        p.write_bytes(gzip.compress(raw,mtime=0) if p.suffix==".gz" else raw)


def per_trace(row, seq):
    target={t for t,_,_ in seq}
    complete_calls={}
    chain=[]
    labels=[]
    skeleton=[]
    batch=0
    open_burst=False
    field_presence=Counter()
    all_call_keys=set()
    for event in row["events"]:
        t=event["seq"]
        kind=event["type"]
        if kind=="tool_call":
            all_call_keys.update(event)
            if not open_burst:
                batch+=1
                open_burst=True
            uid=event["tool_call_id"]
            parents={f:event[f] for f in FIELDS if isinstance(event.get(f),(str,int)) and event.get(f)!=""}
            complete_calls[uid]=(batch,t,parents)
            skeleton.append([t,"c"])
        elif kind=="tool_result":
            open_burst=False
            if t in target:
                label,issued,parents=complete_calls[event["tool_call_id"]]
                chain.append(label)
                labels.append(parents)
                field_presence.update(parents.keys())
                skeleton.append([t,"r",issued])
            else:
                skeleton.append([t,"r"])
        elif kind in BOUNDARY:
            open_burst=False
            skeleton.append([t,"b"])
    assert len(chain)==len(seq)
    native=None
    for f in FIELDS:
        if labels and all(f in parents for parents in labels):
            ids={}
            native=[ids.setdefault(str(parents[f]),len(ids)) for parents in labels]
            break
    ids={}
    burst=[ids.setdefault(j,len(ids)) for j in chain]
    return dict(burst=burst,native=native,skeleton=skeleton,fields=dict(field_presence)),sorted(all_call_keys)


def main(verify):
    ledger=load(HERE.parent/"external/roster.json.gz")
    bank=load(HERE.parent/"external/events.json.gz")
    aligned={}
    all_keys=set()
    task_ids=set()
    stats={}
    with requests.Session() as session:
        for run in (0,1):
            c=Counter()
            for raw in extract.fetch(session,run):
                row=json.loads(raw)
                sid=extract.anon("trace",row["trajectory_id"])
                receipt,seq=extract.project(row,run)
                assert receipt==ledger[sid]
                if receipt["status"]!="included":
                    continue
                assert seq==bank[sid]
                task_ids.add(row["instance_id"].casefold())
                projected,keys=per_trace(row,seq)
                all_keys.update(keys)
                aligned[sid]=projected
                c.update(trajectories=1,events=len(seq),with_search=bool(seq),native_complete=projected["native"] is not None,
                         native_partial=bool(projected["fields"]) and projected["native"] is None)
            stats[str(run)]=dict(c)
    assert set(aligned)==set(bank)
    prev=load(EXP/"graph_memory_round67/unseen/receipts.json.gz")
    previous_swe_agent={label.rsplit("/",1)[0].casefold() for label in prev}
    sheet=Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context/evaluation_library.csv")
    old_meta=load(EXP/"graph_memory_round64/trace_read/inputs.json")
    overlap=dict(SWE_agent_common_instances=len(previous_swe_agent&task_ids))
    if sheet.exists():
        assert extract.digest(sheet.read_bytes())==old_meta["mapping_sha256"]
        with sheet.open(encoding="utf-8-sig",newline="") as src:
            old={i["instance_id"].casefold() for i in csv.DictReader(src)}
        overlap["SWEContextBench_common_instances"]=len(old&task_ids)
    elif verify:
        overlap=load(HERE/"source.json")["overlap"]
    store("ids.json.gz",aligned,verify)
    components={p:hashlib.sha256((HERE/p).read_bytes()).hexdigest() for p in ("ids.json.gz","project.py")}
    store("source.json",dict(files=components,panels=stats,overlap=overlap,call_schema=sorted(all_keys),
                             upstream=load(HERE.parent/"external/seal.json")),verify)
    print(stats,overlap,sorted(all_keys))


if __name__=="__main__":
    main("--verify" in sys.argv)
