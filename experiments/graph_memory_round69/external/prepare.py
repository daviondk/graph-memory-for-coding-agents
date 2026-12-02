"""Separate query announcements from subsequent evidence and private test labels."""
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
from acquire import HERE, R68, digest
from mimo import LINE_NUMBER, SENSITIVE, blocks, content, members, scope_path


def gz_bytes(value):
    return gzip.compress((json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode(),
                         compresslevel=9,mtime=0)


def keep(path,value,verify):
    data=gz_bytes(value)
    if verify:
        assert gzip.decompress(path.read_bytes())==gzip.decompress(data), path
    else:
        path.write_bytes(data)


def record(messages, key):
    clock, groups = {},{}
    calls, replies, info=defaultdict(list),defaultdict(list),Counter()
    for i,m in enumerate(messages):
        msg=m.get("message") or {}
        group=msg.get("id") or f"line-{i}"
        if m.get("type")=="assistant":
            groups.setdefault(group,i*1000)
        for j,b in enumerate(blocks(m)):
            assert j<999
            point=i*1000+j+1
            if m.get("type")=="assistant" and b.get("type")=="tool_use":
                name=b["name"]
                info["calls_"+name]+=1
                if name in ("Glob","Read","Grep"):
                    calls[b["id"]].append((point,b,m.get("cwd") or ""))
                    clock[point]=groups[group]
            if m.get("type")=="user" and b.get("type")=="tool_result":
                replies[b["tool_use_id"]].append((point,b))
    seen_timeline, labels=[],[]
    address=lambda path:digest(key+"/"+path)[:24]
    for tool,entries in calls.items():
        for call,b,cwd in entries:
            name=b["name"]
            out=None
            reason="missing_duplicate"
            if len(entries)==1 and len(replies[tool])==1:
                recv,reply=replies[tool][0]
                if call>=recv or not cwd.startswith("/"):
                    reason="order_or_cwd"
                elif reply.get("is_error"):
                    reason="tool_error"
                else:
                    out=content(reply)
                    reason="invalid_format_or_path"
            params=b.get("input") or {}
            if name=="Read":
                # The announcement provides only its local ID. The address, if
                # confirmed, becomes visible to the policy at receipt time.
                seen_timeline.append((clock[call],"ask",call))
                p=scope_path(params.get("file_path") or "",cwd,False) if out is not None else None
                if p and any(LINE_NUMBER.match(line) for line in out.splitlines()[:3]):
                    target=address(p)
                    labels.append((call,target,"confirmed"))
                    seen_timeline.append((recv,"read",target))
                    info["confirmed"]+=1
                else:
                    labels.append((call,None,reason))
                    info["read_"+reason]+=1
            elif out is not None:
                paths=members(out,params,cwd,name)
                if paths:
                    seen_timeline.append((recv,"search",[address(p) for p in paths]))
                    info["search_"+name]+=1
    assert len(labels)==info["calls_Read"]
    return sorted(seen_timeline),sorted(labels),dict(info)


def prepare(work,verify):
    native_ids=set()
    tasks=set()
    previous=json.loads(gzip.decompress((R68/"mimo/ledger.json.gz").read_bytes()))
    old_files={r[0] for r in previous}
    old_native={r[4] for r in previous}
    old_task={r[5] for r in previous}
    ledger=[]
    observations={}
    labels={}
    for key,cat,n,source_sha in json.loads((work/"verified.json").read_bytes()):
        raw=(work/(key+".jsonl")).read_bytes()
        assert key not in old_files and len(raw)==n and hashlib.sha256(raw).hexdigest()==source_sha
        messages=[json.loads(line) for line in raw.splitlines() if line.strip()]
        ids={m["sessionId"] for m in messages if m.get("sessionId")}
        assert len(ids)==1
        nid=digest(next(iter(ids)))
        first=next((" ".join(b.get("text","") for b in blocks(m) if b.get("type")=="text").strip()
                    for m in messages if m.get("type")=="user" and any(b.get("type")=="text" for b in blocks(m))),"")
        task=digest(" ".join(first.split()))
        if not first or SENSITIVE.search(first):
            reason="missing_or_sensitive"
        elif nid in old_native or task in old_task:
            reason="R68_duplicate"
        elif nid in native_ids or task in tasks:
            reason="within_panel_duplicate"
        else:
            reason="selected"
            native_ids.add(nid)
            tasks.add(task)
            events,truth,stats=record(messages,key)
            observations[key]={"category":cat,"events":events,"counts":stats}
            labels[key]=truth
        ledger.append([key,cat,n,source_sha,nid,task,reason])
    assert len(ledger)==272
    keep(HERE/"ledger.json.gz",ledger,verify)
    keep(work/"observations.json.gz",observations,verify)
    keep(work/"labels.json.gz",labels,verify)
    return len(observations)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work",type=Path)
    cli.add_argument("--verify",action="store_true")
    a=cli.parse_args()
    print(prepare(a.work,a.verify))
