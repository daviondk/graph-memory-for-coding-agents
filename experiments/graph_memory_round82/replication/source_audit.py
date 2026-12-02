"""Re-read both author shards and check the provenance of each included search frame."""
import argparse
from collections import Counter
from hashlib import sha256
from pathlib import PurePosixPath

import requests

from prepare import HERE, OBJECTS, ROSTER, anon, load, project, save, slices


def independent_ids(uid, result):
    success=result["content"]["success"]
    (workspace, group),=success["workspaceResults"].items()
    if success["outputMode"]=="files_with_matches":
        paths=group["files"]["files"]
    else:
        assert success["outputMode"]=="content"
        paths=[m["file"] for m in group["content"]["matches"]]
    root=workspace.replace("\\","/").rstrip("/")
    values=[]
    for path in paths:
        pp=PurePosixPath(path.replace("\\","/"))
        pp=pp.relative_to(PurePosixPath(root)) if pp.is_absolute() else pp
        assert ".." not in pp.parts and pp.parts
        payload=("r82-cursor/"+uid+"/"+root+"\0"+pp.as_posix()).encode()
        values.append(int.from_bytes(sha256(payload).digest()[:7],"big")>>4)
    return values


def audit(verify):
    allow={v["task"]:v["project"] for v in load(ROSTER).values() if v["status"]=="included"}
    bank,roster=load(HERE/"events.json.gz"),load(HERE/"roster.json.gz")
    summary={}
    seen=set()
    with requests.Session() as session:
        for run in OBJECTS:
            c=Counter()
            for row in slices(session,run):
                sid,raw,events=project(row,run,allow)
                assert raw==roster[sid] and sid not in seen
                seen.add(sid)
                if events is None:
                    continue
                assert events==bank[sid]
                completed={e["seq"]:e for e in row["events"] if e["type"]=="tool_result"}
                calls={e["tool_call_id"]:e for e in row["events"] if e["type"]=="tool_call" and e.get("tool")=="grep"}
                c["eligible_sessions"]+=1
                for e in row["events"]:
                    if e["type"]=="agent_step":
                        c["top_level_agent_step_records"]+=1
                for seq,ids in bank[sid]:
                    result=completed[seq]
                    call=calls[result["tool_call_id"]]
                    assert call["seq"]<seq and result["status"]=="success"
                    assert independent_ids(sid,result)==ids
                    c["paired_native_results"]+=1
                    c["verified_file_mentions"]+=len(ids)
                    for e in (call,result):
                        inv=e.get("invocation")
                        if inv:
                            c["admitted_events_with_invocation"]+=1
                            if any(any(word in k.lower() for word in ("parent","branch","thread","subagent","session"))
                                   for k in inv):
                                c["invocations_with_lineage_fields"]+=1
            summary[run]=dict(c)
    assert seen==set(roster)
    save(HERE/"source-audit.json",summary,verify)
    print(summary)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    audit(cli.parse_args().verify)
