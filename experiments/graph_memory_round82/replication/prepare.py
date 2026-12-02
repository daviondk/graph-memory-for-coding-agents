"""Stream the pinned Cursor gzip members and retain only de-identified native grep results."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import posixpath
import time
import zlib

import requests

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
ROSTER = EXP/"graph_memory_round71/external/roster.json.gz"
REV = "cdae27cdd16673f0c682871ad55d325f24cc7020"
SOURCE = "https://huggingface.co/datasets/ibragim-bad/swe_rebench_07_2026_trajectories"
OBJECTS = {
    "1": (11647253,"d8480a2e22601641bc77a48294f813372357779840016407e629505ec44920ec"),
    "2": (12550721,"7e61f9e178378649f1fb18ecef15225daeadfc5dc3f303909a3f5007f4192841"),
}
SCHEMA_TASK = "13774b824e7c499f6291"


def load(p):
    b=p.read_bytes()
    return json.loads(gzip.decompress(b) if p.suffix==".gz" else b)


def save(p, value, verify):
    data=(json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        assert data == (gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())
    else:
        with p.open("xb") as f:
            f.write(gzip.compress(data,mtime=0) if p.suffix==".gz" else data)


def anon(kind,value):
    return sha256(("swe-rebench-r71/"+kind+"/"+value).encode()).hexdigest()[:20]


def slices(session, run):
    size, expected = OBJECTS[run]
    compressed=sha256()
    parser=zlib.decompressobj(31)
    remainder=b""
    for lo in range(0,size,1024*1024):
        hi=min(lo+1024*1024-1,size-1)
        uri=f"{SOURCE}/resolve/{REV}/trajectories/cursor/run_{run}.jsonl.gz?r82={lo}-{hi}"
        for attempt in range(3):
            try:
                with session.get(uri,headers={"Range":f"bytes={lo}-{hi}","Accept-Encoding":"identity"},
                                 stream=True,timeout=(8,24)) as r:
                    r.raise_for_status()
                    assert r.status_code==206 and r.headers["Content-Range"]==f"bytes {lo}-{hi}/{size}"
                    chunk=r.raw.read(hi-lo+2)
                    assert len(chunk)==hi-lo+1
                break
            except (OSError,requests.RequestException):
                if attempt==2:
                    raise
                time.sleep(1)
        compressed.update(chunk)
        lines=(remainder+parser.decompress(chunk)).split(b"\n")
        remainder=lines.pop()
        for line in lines:
            if line:
                yield json.loads(line)
    remainder+=parser.flush()
    if remainder.strip():
        yield json.loads(remainder)
    assert parser.eof and not parser.unused_data and compressed.hexdigest()==expected


def canonical(workspace,path):
    if not isinstance(path,str) or not path or any(ord(c)<32 for c in path):
        return None
    path=path.replace("\\","/")
    root=workspace.replace("\\","/").rstrip("/")
    if ".." in path.split("/"):
        return None
    if path.startswith("/"):
        if not root or not path.startswith(root+"/"):
            return None
        path=path[len(root)+1:]
    path=posixpath.normpath(path)
    if path in (".","..") or path.startswith("/") or ":" in path.split("/")[0]:
        return None
    return root+"\0"+path


def parse_result(event,args):
    if event.get("status")!="success" or event.get("error"):
        return "unsuccessful",[]
    if event.get("truncated") or event.get("omitted_reason") or event.get("completeness")=="partial":
        return "partial_outer",[]
    if args.get("offset",0)!=0:
        return "offset",[]
    data=event.get("content")
    success=data.get("success") if isinstance(data,dict) else None
    if not isinstance(success,dict):
        return "unstructured",[]
    work=success.get("workspaceResults")
    if not isinstance(work,dict) or len(work)!=1:
        return "workspace",[]
    root,group=next(iter(work.items()))
    mode=success.get("outputMode")
    kind={"content":"content","files_with_matches":"files"}.get(mode)
    if not kind or not isinstance(group,dict) or not isinstance(group.get(kind),dict):
        return "mode",[]
    detail=group[kind]
    if any(detail.get(k) is not False for k in ("clientTruncated","ripgrepTruncated")):
        return "partial_inner",[]
    if kind=="files":
        paths=detail.get("files")
        if not isinstance(paths,list) or detail.get("totalFiles")!=len(paths):
            return "file_count",[]
        observed=len(paths)
    else:
        groups=detail.get("matches")
        if not isinstance(groups,list) or any(not isinstance(g,dict) or "file" not in g for g in groups):
            return "content_shape",[]
        paths=[g["file"] for g in groups]
        counts=[detail.get(k) for k in ("totalMatchedLines","totalLines")]
        if not all(type(v) is int and v>=0 for v in counts):
            return "content_count",[]
        observed=max(counts)
    limits=[n for n in (args.get("headLimit"),detail.get("headLimitApplied")) if type(n) is int and n>0]
    if limits and observed>=min(limits):
        return "at_limit",[]
    if not 1<=len(paths)<=20:
        return "empty_or_large",[]
    paths=[canonical(root,p) for p in paths]
    if None in paths or len(set(paths))!=len(paths):
        return "address",[]
    return "accepted_"+kind,paths


def project(row,run,allow):
    assert row["schema_version"]=="1.1.0" and row["run"]["index"]==int(run)
    assert row["participant"]["scaffold"]=="cursor" and row["participant"]["model"]=="composer-2.5"
    uid=anon("trace",row["trajectory_id"])
    task=anon("task",row["instance_id"])
    project=anon("project",row["repository"] or "")
    record=dict(task=task,project=project,run=run)
    if allow.get(task)!=project or task==SCHEMA_TASK:
        record["status"]="schema_task" if task==SCHEMA_TASK else "outside_r71_roster"
        return uid,record,None
    record["status"]="included"
    pending,codes= {},{}
    counters=Counter()
    events=[]
    last=-1
    for e in row["events"]:
        seq=e["seq"]
        assert seq>last
        last=seq
        if e["type"]=="tool_call" and e.get("tool")=="grep":
            ident=e["tool_call_id"]
            assert ident not in pending
            args=e.get("input") or {}
            pending[ident]={k:args[k] for k in ("offset","headLimit") if k in args}
            counters["calls"]+=1
        elif e["type"]=="tool_result" and e.get("tool_call_id") in pending:
            reason,paths=parse_result(e,pending.pop(e["tool_call_id"]))
            counters[reason]+=1
            if paths:
                ids=[]
                for p in paths:
                    code=int(sha256(("r82-cursor/"+uid+"/"+p).encode()).hexdigest()[:13],16)
                    assert code not in codes or codes[code]==p
                    codes[code]=p
                    ids.append(code)
                events.append([seq,ids])
                counters["mentions"]+=len(ids)
    counters["unpaired"]=len(pending)
    record["counts"]=dict(counters)
    return uid,record,events


def prepare(verify):
    allow={}
    for row in load(ROSTER).values():
        if row["status"]=="included":
            assert row["task"] not in allow or allow[row["task"]]==row["project"]
            allow[row["task"]]=row["project"]
    ledger,bank={},{}
    with requests.Session() as session:
        for run in OBJECTS:
            tasks=set()
            for row in slices(session,run):
                uid,r,events=project(row,run,allow)
                assert uid not in ledger and r["task"] not in tasks
                ledger[uid]=r
                tasks.add(r["task"])
                if events is not None:
                    bank[uid]=events
            assert len(tasks)==111
    save(HERE/"events.json.gz",bank,verify)
    save(HERE/"roster.json.gz",ledger,verify)
    receipt={"revision":REV,"objects":OBJECTS,"roster_r71":sha256(ROSTER.read_bytes()).hexdigest(),
             "files":{f:sha256((HERE/f).read_bytes()).hexdigest() for f in ("events.json.gz","roster.json.gz","prepare.py")}}
    save(HERE/"source.json",receipt,verify)
    for run in OBJECTS:
        included=[bank[u] for u,v in ledger.items() if v["run"]==run and u in bank]
        print(run,len(included),sum(bool(es) for es in included),sum(map(len,included)),"native grep frames")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true",help="Repeat both author archive reads and compare numeric records.")
    prepare(cli.parse_args().verify)
