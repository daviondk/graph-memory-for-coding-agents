"""Project strictly observed file prefixes from a new complete set of public tool traces."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

import requests

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"external"))
import extract

RUN2=(4215563,"080feee6b4dec0ba523dc9af084c0b0ae6225fe3deb28c7264e219a39e75a153")
MATCH=re.compile(r"^([^:\n]+?):(\d+):")
CONTEXT=re.compile(r"^(.+?)-(\d+)-")


def load(p):
    p=Path(p)
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())


def store(name,obj,verify):
    p=HERE/name
    data=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        assert json.loads(data)==load(p),p
    else:
        p.write_bytes(gzip.compress(data,mtime=0) if p.suffix==".gz" else data)


def observed(event,args):
    text=event.get("content")
    if not isinstance(text,str) or not text.strip():
        return "empty",[]
    if event.get("truncated") or event.get("omitted_reason") or event.get("completeness")=="partial":
        return "partial",[]
    if event.get("content_bytes_original",len(text.encode()))!=len(text.encode()):
        return "partial",[]
    lines=text.splitlines()
    if len(lines)>200:
        return "over_200",[]
    offset=args.get("offset") or 0
    limit=args.get("head_limit") or 0
    if not isinstance(offset,int) or not isinstance(limit,int) or offset>0 or limit>0 and len(lines)>=limit:
        return "pagination_or_cap",[]
    found={}
    for line in lines:
        if not line.strip() or line.strip()=="--":
            continue
        m=MATCH.match(line)
        candidate=m if m else CONTEXT.match(line)
        if not candidate or int(candidate[2])<1:
            return "not_pure_locations",[]
        status,names=extract.parse_paths({"content":candidate[1]})
        if status!="accepted" or len(names)!=1:
            return "not_pure_locations",[]
        if m:
            found[names[0]]=None
        if len(found)>20:
            return "over_20_files",[]
    return ("accepted",list(found)) if found else ("no_match",[])


def build(row,reference):
    source_by_step={}
    counts=Counter()
    calls={}
    for event in row["events"]:
        if event["type"]=="tool_call" and event.get("tool") in ("Glob","Grep"):
            calls[event["tool_call_id"]]=event
            continue
        if event["type"]!="tool_result" or event.get("tool_call_id") not in calls:
            continue
        call=calls.pop(event["tool_call_id"])
        args=call.get("input") or {}
        tool=call["tool"]
        mode=args.get("output_mode","files_with_matches") if tool=="Grep" else "files_with_matches"
        if mode not in ("files_with_matches","content"):
            continue
        if mode=="content":
            counts["content_results"]+=1
        if event.get("status")!="success" or event.get("error"):
            if mode=="content":
                counts["unsuccessful"]+=1
            continue
        if mode=="content":
            reason,paths=observed(event,args)
            counts[reason]+=1
        else:
            reason,paths=extract.parse_paths(event)
        if reason=="accepted":
            source_by_step[event["seq"]]=(mode,paths)
    ids,remap={},{}
    combined,clean=[],[]
    for time,(mode,paths) in source_by_step.items():
        found=[ids.setdefault(p,len(ids)+1) for p in paths]
        ev=[time,len(found),found]
        combined.append(ev)
        if mode=="files_with_matches":
            clean.append(ev)
    normalized=[[t,d,[remap.setdefault(v,len(remap)+1) for v in values]] for t,d,values in clean]
    assert normalized==reference
    assert all(t<s for (t,*_),(s,*_) in zip(combined,combined[1:]))
    return dict(clean=clean,expanded=combined),dict(counts)


def main(verify):
    extract.OBJECTS=[*extract.OBJECTS[:2],RUN2]
    ledger={}
    bank={}
    with requests.Session() as session:
        rows=extract.fetch(session,2)
    assert len(rows)==111
    for raw in rows:
        row=json.loads(raw)
        sid=extract.anon("trace",row["trajectory_id"])
        assert sid not in ledger
        receipt,seq=extract.project(row,2)
        if receipt["status"]=="included":
            bank[sid],counts=build(row,seq)
            receipt["content"]=counts
            for f in ("resolved","evaluation_matches_selected"):
                value=row["evaluation"].get(f)
                assert value is None or isinstance(value,bool)
                receipt[f]=value
        ledger[sid]=receipt
    store("events.json.gz",bank,verify)
    store("roster.json.gz",ledger,verify)
    store("seal.json",dict(archive=RUN2,source=extract.REV,files={n:hashlib.sha256((HERE/n).read_bytes()).hexdigest()
                           for n in ("project2.py","roster.json.gz","events.json.gz")}),verify)
    print(len(bank),sum(len(s["clean"]) for s in bank.values()),sum(len(s["expanded"]) for s in bank.values()))


if __name__=="__main__":
    main("--verify" in sys.argv)
