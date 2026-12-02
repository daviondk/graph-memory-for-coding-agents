"""Verify raw native Read intervals and the causal provenance of every retained search without scoring."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import PurePosixPath
import sys

import requests

from prepare import HERE,RUN2,RUN3,CD,extract,file_id,observed,resolve,save,SPECIAL


def load(name):
    p=HERE/name
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())


def independently_resolve(text,root,cwd):
    if not isinstance(text,str) or not text or "\\" in text:
        return None
    p=PurePosixPath(text)
    if not p.is_absolute():
        if cwd is None:
            return None
        p=PurePosixPath(root)/cwd/p
    if not p.is_relative_to(root) or ".." in p.parts:
        return None
    relative=p.relative_to(root)
    if any(v in SPECIAL or v.startswith(".env.") for v in relative.parts) or relative.name.endswith((".pem",".key")):
        return None
    return relative.as_posix()


def inspect(row,sid,record,counters):
    root="/"+row["repository"].split("/")[-1]
    start={e["tool_call_id"]:e for e in row["events"] if e["type"]=="tool_call"}
    end={e["tool_call_id"]:e for e in row["events"] if e["type"]=="tool_result"}
    timeline={e["seq"]:e for e in row["events"]}
    assert len(timeline)==len(row["events"])
    bases={}
    cwd=""
    for t,event in sorted(timeline.items()):
        if event["type"]=="tool_call":
            bases[t]=cwd
            cmd=(event.get("input") or {}).get("command")
            if event.get("tool")=="Bash" and isinstance(cmd,str) and CD.search(cmd):
                cwd=None
        if event["type"]=="tool_result" and event["tool_call_id"] in start:
            issue=start[event["tool_call_id"]]
            args=issue.get("input") or {}
            cmd=args.get("command")
            if issue.get("tool")=="Bash" and isinstance(cmd,str) and cmd.strip() in ("pwd","pwd -P") and event.get("status")=="success":
                value=event.get("content")
                if isinstance(value,str) and value.strip().startswith("/") and len(value.strip().splitlines())==1:
                    path=independently_resolve(value.strip(),root,None)
                    if path is not None:
                        cwd="" if path=="." else path
    all_reads=[e["seq"] for e in row["events"] if e["type"]=="tool_call" and e.get("tool")=="Read"]
    assert all_reads==[e[0] for e in record["reads"]]
    seen={}
    def check_id(name,i):
        x=int.from_bytes(hashlib.sha256(("r71-next/"+sid+"/"+name).encode()).digest()[:7],"big")>>4
        assert x==i and seen.setdefault(i,name)==name
    for t,finish,ok,p in record["reads"]:
        event=timeline[t]
        response=end.get(event["tool_call_id"])
        assert (response and response["seq"])==finish
        assert ok is bool(response and response.get("status")=="success" and not response.get("error"))
        assert finish is None or t<finish
        if p is not None:
            assert ok
            name=independently_resolve(event["input"]["file_path"],root,bases[t])
            assert name is not None
            check_id(name,p)
            counters["read_addresses"]+=1
        counters["read_intervals"]+=1
    last=-1
    for t,done,label,ids in record["search"]:
        source,response=timeline[t],timeline[done]
        assert done>t and done>last and source["tool_call_id"]==response["tool_call_id"] and response["status"]=="success"
        last=done
        if label=="content":
            why,names=observed(response,source["input"])
            assert source["tool"]=="Grep" and source["input"]["output_mode"]=="content"
        else:
            why,names=extract.parse_paths(response)
            assert label=="list" and source["tool"] in ("Glob","Grep")
        assert why=="accepted" and len(set(ids))==len(ids)==len(names)
        for path,i in zip(names,ids):
            rel=independently_resolve(path,root,bases[t])
            assert rel is not None
            check_id(rel,i)
        counters["search_addresses"]+=len(ids)
        counters["search_intervals"]+=1


def main(verify):
    data=load("episodes.json.gz")
    receipt=load("source.json")
    for f,h in receipt["files"].items():
        assert hashlib.sha256((HERE/f).read_bytes()).hexdigest()==h
    assert resolve("/lib/abc.py","/library","",True)[0] is None
    assert resolve("abc.py","/library",None,True)[0] is None
    assert resolve("/library/../abc.py","/library","",True)[0] is None
    assert file_id("anon","one/thing.py")!=file_id("anon","two/thing.py")
    extract.OBJECTS=[*extract.OBJECTS[:2],RUN2,RUN3]
    counters=Counter()
    seen=set()
    with requests.Session() as session:
        for raw in extract.fetch(session,3):
            row=json.loads(raw)
            sid=extract.anon("trace",row["trajectory_id"])
            if sid in data:
                inspect(row,sid,data[sid],counters)
                seen.add(sid)
    assert seen==set(data)
    save("audit.json",dict(counters,trajectories=len(seen)),verify)
    print(dict(counters))


if __name__=="__main__":
    main("--verify" in sys.argv)
