"""Replay native MiMo tool receipts without releasing task or file text."""
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import posixpath
import re

from extract import HERE, EXPERIMENTS, SENSITIVE, LINE_NUMBER, digest, parse_paths, scope_path, store
from score import replay


def blocks(message):
    payload = (message.get("message") or {}).get("content")
    if isinstance(payload, list):
        return payload
    return [{"type":"text","text":payload}] if isinstance(payload,str) else []


def content(block):
    raw = block.get("content")
    if isinstance(raw,str):
        return raw
    if isinstance(raw,list) and all(b.get("type")=="text" for b in raw):
        return "\n".join(b.get("text","") for b in raw)
    return ""


def members(out, inputs, cwd, kind):
    if kind=="Grep" and inputs.get("output_mode","files_with_matches")!="files_with_matches":
        return None
    if inputs.get("offset",0) or not cwd.startswith("/"):
        return None
    text = out.strip()
    lines = text.splitlines()
    if not lines:
        return None
    if kind=="Grep":
        header = re.fullmatch(r"Found (\d+) files?(?: limit: (\d+))?",lines[0].strip(),re.I)
        if not header:
            return None
        lines = [p for p in lines[1:] if p.strip()]
        if int(header[1])!=len(lines) or (header[2] and len(lines)>=int(header[2])):
            return None
        head_limit = inputs.get("head_limit")
        if isinstance(head_limit,int) and 0<head_limit<=len(lines):
            return None
    search_root = inputs.get("path") or cwd
    if posixpath.normpath(posixpath.join(cwd,search_root))!=posixpath.normpath(cwd):
        if any(not p.strip().startswith("/") for p in lines):
            return None
    return parse_paths("\n".join(lines),cwd,False)


def parse_trace(msgs, file_digest):
    calls, results, stats = defaultdict(list), defaultdict(list), Counter()
    for i, msg in enumerate(msgs):
        for j,b in enumerate(blocks(msg)):
            assert j<1000
            point = i*1000+j
            if msg.get("type")=="assistant" and b.get("type")=="tool_use":
                stats["calls_"+b["name"]]+=1
                if b["name"] in ("Read","Glob","Grep"):
                    calls[b["id"]].append((point,b,msg.get("cwd") or ""))
            if msg.get("type")=="user" and b.get("type")=="tool_result":
                results[b["tool_use_id"]].append((point,b))
    out_events = []
    path_id = lambda p: digest(file_digest+"/"+p)[:24]
    for key,entries in calls.items():
        if len(entries)!=1 or len(results[key])!=1:
            stats["missing_duplicate_pair"]+=1
            continue
        call,b,cwd = entries[0]
        receipt,reply = results[key][0]
        if receipt<=call or reply.get("is_error") or not cwd.startswith("/"):
            stats["invalid_order_error_or_cwd"]+=1
            continue
        name, args = b["name"],b.get("input") or {}
        output = content(reply)
        if name=="Read":
            path = scope_path(args.get("file_path") or "",cwd,False)
            if path and any(LINE_NUMBER.match(line) for line in output.splitlines()[:3]):
                out_events.append([call,receipt,"read",path_id(path)])
                stats["reads"]+=1
            else:
                stats["unverified_read_or_outside_root"]+=1
        else:
            paths = members(output,args,cwd,name)
            if paths:
                out_events.append([call,receipt,"list",[path_id(p) for p in paths]])
                stats["search_"+name]+=1
            else:
                stats["invalid_list_"+name]+=1
    return sorted(out_events,key=lambda e:e[1] if e[2]=="list" else e[0]),dict(stats)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work",type=Path)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    roster=json.loads((args.work/"receipts.json").read_bytes())
    assert len(roster)==len({r[0] for r in roster})==71
    old1=json.loads(gzip.decompress((EXPERIMENTS/"graph_memory_round64/trace_read/sequences.json.gz").read_bytes()))
    oldids={r["session"] for r in old1}
    old2=json.loads(gzip.decompress((HERE/"ledger.json.gz").read_bytes()))
    nvidia={r[0] for r in old2}
    old_swe=json.loads((EXPERIMENTS/"graph_memory_round67/unseen/cohort.json").read_bytes())
    old_task_ids=set(old_swe["tasks"])
    selected, ledger, tasks, native_ids=[],[],set(),set()
    for file_id,cat,size,checksum in sorted(roster):
        data=(args.work/(file_id+".jsonl")).read_bytes()
        assert len(data)==size and hashlib.sha256(data).hexdigest()==checksum
        msgs=[json.loads(line) for line in data.splitlines() if line.strip()]
        ids={m["sessionId"] for m in msgs if m.get("sessionId")}
        assert len(ids)==1
        native=next(iter(ids))
        first=next((" ".join(b.get("text","") for b in blocks(m) if b.get("type")=="text").strip()
                    for m in msgs if m.get("type")=="user" and any(b.get("type")=="text" for b in blocks(m))),"")
        task=digest(" ".join(first.split()))
        reason="selected"
        if not first or SENSITIVE.search(first):
            reason="missing_or_sensitive"
        elif native in native_ids or task in tasks:
            reason="duplicate"
        elif native in old_task_ids or digest("trace-v1/"+native)[:16] in oldids or digest(native) in nvidia:
            reason="overlap_identifier"
        ledger.append([file_id,cat,size,checksum,digest(native),task,reason])
        if reason!="selected":
            continue
        native_ids.add(native)
        tasks.add(task)
        events,counts=parse_trace(msgs,file_id)
        selected.append(dict(trace=file_id,repo=None,task=task,category=cat,events=events,counts=counts))
    rows,result=replay(selected,cluster="trace")
    for group in result["hit1"].values():
        group.pop("projects",None)
    root=HERE/"mimo"
    root.mkdir(exist_ok=True)
    for name,value in [("ledger.json.gz",ledger),("events.json.gz",selected),
                       ("views.json.gz",rows),("results.json",result)]:
        store("mimo/"+name,value,args.verify)
    print(Counter(r[-1] for r in ledger))
    print(json.dumps({k:v for k,v in result.items() if k!="per_trace"},indent=2))


if __name__=="__main__":
    main()
