"""Causally project repository addresses and native Read timing; never score or rank a target."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

import requests

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"external_content"))
from project2 import observed,RUN2
import extract

RUN3=(4133270,"0c9e7d612a61d9a49c92fd4d45e4b10a9a61954d602bf2b4234e5e755719a3f0")
CD=re.compile(r"(?:^|[;&|()\n]\s*)\s*(?:builtin\s+|command\s+)?(?:cd|pushd|popd)(?=\s|$)")
PATH=re.compile(r"^[\w.@+-]+(?:/[\w.@+-]+)*$")
SPECIAL={".git",".ssh",".gnupg",".aws",".env","id_rsa","id_ed25519","credentials.json"}


def save(name,obj,verify):
    p=HERE/name
    data=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        old=p.read_bytes()
        assert data==(gzip.decompress(old) if p.suffix==".gz" else old),p
    else:
        p.write_bytes(gzip.compress(data,mtime=0) if p.suffix==".gz" else data)


def resolve(raw,root,cwd,file):
    if not isinstance(raw,str) or not raw or raw!=raw.strip() or "\\" in raw:
        return None,"invalid"
    s=raw
    while s.startswith("./"):
        s=s[2:]
    if not s or s==".":
        return (cwd,None) if not file and cwd is not None else (None,"invalid")
    absolute=s.startswith("/")
    if not absolute and cwd is None:
        return None,"unknown_cwd"
    clean=s.strip("/")
    if not PATH.fullmatch(clean) or any(t in (".","..") for t in clean.split("/")) or "//" in s:
        return None,"invalid"
    if absolute:
        if s.rstrip("/")==root:
            return (None,"invalid") if file else ("",None)
        if not s.startswith(root+"/"):
            return None,"outside_root"
        rel=s[len(root)+1:]
    else:
        rel=(cwd+"/" if cwd else "")+s
    rel=rel.rstrip("/")
    parts=rel.split("/")
    if any(v in SPECIAL or v.startswith(".env.") for v in parts) or parts[-1].endswith((".pem",".key")):
        return None,"restricted"
    if file:
        ok,single=extract.parse_paths({"content":rel})
        if s.endswith("/") or ok!="accepted" or single!=[rel]:
            return None,"not_file"
    return rel,None


def file_id(sid,rel):
    return int(hashlib.sha256(("r71-next/"+sid+"/"+rel).encode()).hexdigest()[:13],16)


def record(row,sid,meta):
    root="/"+row["repository"].rsplit("/",1)[1]
    assert PATH.fullmatch(root[1:]) and "/" not in root[1:]
    cwd=""
    dictionary={}
    reads=[]
    sources=[]
    calls={}
    c=Counter()
    def address(rel):
        i=file_id(sid,rel)
        assert dictionary.setdefault(i,rel)==rel
        return i

    for event in row["events"]:
        t=event["seq"]
        event_type=event["type"]
        if event_type=="tool_call":
            tool=event.get("tool")
            if tool not in ("Read","Glob","Grep","Bash"):
                continue
            args=event.get("input") or {}
            uid=event["tool_call_id"]
            assert uid not in calls
            current=dict(start=t,tool=tool,base=cwd,args=args)
            calls[uid]=current
            if tool=="Read":
                raw=args.get("file_path")
                rel,reason=resolve(raw,root,cwd,True)
                c["read_calls"]+=1
                c["read_"+(reason or ("absolute" if raw.startswith("/") else "relative"))]+=1
                if reason=="outside_root" and isinstance(raw,str) and raw.startswith("/"):
                    c["read_other_absolute_mount"]+=1
                current["path"]=rel
                current["index"]=len(reads)
                reads.append([t,None,False,None])
            elif tool=="Bash":
                command=args.get("command")
                if isinstance(command,str) and CD.search(command):
                    cwd=None
                    c["cwd_change_signals"]+=1
                current["pwd"]=isinstance(command,str) and command.strip() in ("pwd","pwd -P")
            continue
        if event_type!="tool_result":
            continue
        action=calls.pop(event.get("tool_call_id"),None)
        if action is None:
            continue
        ok=event.get("status")=="success" and not event.get("error")
        kind=action["tool"]
        if kind=="Bash":
            if action["pwd"] and ok:
                loc=event.get("content")
                if isinstance(loc,str) and loc.strip().startswith("/") and len(loc.strip().splitlines())==1:
                    rel,error=resolve(loc.strip(),root,None,False)
                    if error is None:
                        cwd=rel
                        c["cwd_observed"]+=1
            continue
        if kind=="Read":
            entry=reads[action["index"]]
            assert entry[0]<t and entry[1] is None
            entry[1],entry[2]=t,bool(ok)
            if ok and action["path"] is not None:
                entry[3]=address(action["path"])
                c["read_ok_address"]+=1
            c["read_ok" if ok else "read_failed"]+=1
            continue
        if not ok:
            continue
        args=action["args"]
        mode=args.get("output_mode","files_with_matches") if kind=="Grep" else "files_with_matches"
        if mode=="content":
            why,paths=observed(event,args)
        elif mode=="files_with_matches":
            why,paths=extract.parse_paths(event)
        else:
            continue
        if why!="accepted":
            continue
        c["accepted_before_canonicalization"]+=1
        base=action["base"]
        explicit=args.get("path")
        ids=[]
        why=None
        for path in paths:
            rel,why=resolve(path,root,base,True)
            if why:
                break
            if not path.startswith("/") and explicit:
                target,failure=resolve(explicit,root,base,False)
                if failure or (target and not (target==rel or rel.startswith(target+"/"))):
                    why="explicit_base_ambiguous"
                    break
            ids.append(address(rel))
        if not why and len(set(ids))!=len(ids):
            why="collapsed_aliases"
        if why:
            c["search_drop_"+why]+=1
            continue
        label="content" if mode=="content" else "list"
        sources.append([action["start"],t,label,ids])
        c["search_"+label]+=1
    c["read_unclosed"]=sum(e[1] is None for e in reads)
    return dict(task=meta["task"],project=meta["project"],search=sources,reads=reads),dict(c)


def main(verify):
    extract.OBJECTS=[*extract.OBJECTS[:2],RUN2,RUN3]
    episodes,ledger={},{}
    total=Counter()
    with requests.Session() as session:
        rows=extract.fetch(session,3)
    assert len(rows)==111
    for raw in rows:
        row=json.loads(raw)
        sid=extract.anon("trace",row["trajectory_id"])
        receipt,_=extract.project(row,3)
        unit={k:receipt[k] for k in ("task","project","status")}
        ledger[sid]=unit
        if receipt["status"]=="included":
            episodes[sid],counts=record(row,sid,unit)
            unit["counts"]=counts
            total.update(counts)
    assert len(ledger)==111
    save("episodes.json.gz",episodes,verify)
    save("roster.json.gz",ledger,verify)
    files={f:extract.digest((HERE/f).read_bytes()) for f in ("episodes.json.gz","roster.json.gz","prepare.py")}
    save("source.json",dict(files=files,archive=RUN3,source=extract.REV,counts=dict(total),included=len(episodes)),verify)
    print(len(episodes),dict(total))


if __name__=="__main__":
    main("--verify" in sys.argv)
