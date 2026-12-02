"""Read the sealed objects independently; store only anonymous paths and confirmed operation labels."""
import hashlib
import json
import re
import time
from collections import Counter
from pathlib import PurePosixPath
from urllib.parse import quote
from cohort import HERE,S3,read,save,sha,get

SEARCH={"FindClass","FindFunction","FindCodeSnippet","SemanticSearch","GrepTool","ListFiles","Glob"}
NUMBERED=re.compile(r"(?m)^[ \t]*\d+[ \t]*(?:→|:|\||\t)")


def path(value):
    if not isinstance(value,str):
        return None
    s=value.strip().replace("\\","/")
    for prefix in ("/testbed/","/repo/"):
        if s.startswith(prefix):
            s=s[len(prefix):]
            break
    p=PurePosixPath(s)
    if p.is_absolute() or not p.parts or ".." in p.parts or ":" in p.parts[0] or "\n" in s:
        return None
    return p.as_posix()


def record_path(v):
    if isinstance(v,dict):
        return path(v.get("file_path") or v.get("path"))
    return path(v)


def paths(value):
    if not isinstance(value,list):
        return []
    ranked=[]
    for i,rec in enumerate(value):
        p=record_path(rec)
        if p:
            order=rec.get("rank") if isinstance(rec,dict) else None
            ranked.append((order if isinstance(order,(float,int)) else i,i,p))
    return list(dict.fromkeys(r[2] for r in sorted(ranked)))


def parts(n):
    if "action_steps" in n:
        return n.get("action_steps") or []
    return [n] if n.get("action") else []


def fields(step):
    a=step.get("action") or {}
    name=str(a.get("action_args_class") or a.get("name") or "").split(".")[-1].removesuffix("Args")
    o=step.get("observation") or {}
    props=o.get("properties") or {}
    bad=(not o or o.get("expect_correction") or o.get("error") or props.get("error") or props.get("fail_reason")
         or props.get("success") is False)
    return name,a,o,props,bool(bad)


def retrieval(n,steps,count):
    if n.get("name")=="IdentifyCode" and isinstance((n.get("properties") or {}).get("ranked_spans"),list):
        count["native_ranked_state"]+=1
        return paths(n["properties"]["ranked_spans"])
    if len(steps)!=1:
        return []
    name,a,o,p,bad=fields(steps[0])
    if name not in SEARCH:
        return []
    count["search_nodes"]+=1
    if bad:
        count["search_error"]+=1
        return []
    key="matches" if name=="GrepTool" else "files" if name in ("Glob","ListFiles") else "search_hits"
    fs=paths(p.get(key))
    count["search_results_structured" if fs else "search_empty_or_unstructured"]+=1
    if fs:
        count["source_"+name]+=1
    return fs


def target(steps,count):
    if len(steps)!=1:
        count["multiple_action_nodes" if steps else "nodes_without_action"]+=1
        return None
    n,a,o,p,bad=fields(steps[0])
    cmd=a.get("command")
    is_read=n in ("ReadFile","ReadCode","Read","ViewCode") or (n=="EditActionArguments" and cmd=="view")
    is_edit=n in ("StringReplace","Insert") or (n=="EditActionArguments" and cmd in ("str_replace","insert"))
    if not (is_read or is_edit):
        count["other_single_action"]+=1
        return None
    count["read_edit_attempts"]+=1
    if bad:
        count["failed_read_edit"]+=1
        return None
    requested=paths(a.get("files")) if n=="ViewCode" else [record_path(a)]
    if len(requested)!=1 or not requested[0]:
        count["ambiguous_or_missing_requested_path"]+=1
        return None
    f=requested[0]
    changes=[v for v in (o.get("artifact_changes") or []) if v.get("artifact_type")=="file" and path(v.get("artifact_id"))==f]
    if is_read:
        observed=p.get("files") or {}
        ok=(bool(changes) or (isinstance(observed,dict) and f in {path(k) for k in observed})
            or NUMBERED.search(str(o.get("message") or "")) is not None)
    else:
        ok=(any(v.get("change_type") in ("updated","modified","changed") for v in changes) or bool(p.get("diff")))
    if not ok:
        count["no_confirmation"]+=1
        return None
    count["confirmed_read" if is_read else "confirmed_edit"]+=1
    return ("read" if is_read else "edit"),f


def native_nodes(info):
    if isinstance(info.get("nodes"),list):
        return [(n.get("node_id"),n.get("parent_id"),n) for n in info["nodes"]]
    if isinstance(info.get("transitions"),list):
        return [(n.get("id"),n.get("previous_state_id"),n) for n in info["transitions"]]
    if isinstance(info.get("root"),dict):
        stack=[(info["root"],None)]
        out=[]
        while stack:
            n,parent=stack.pop()
            nid=n.get("node_id",n.get("id"))
            out.append((nid,parent,n))
            stack.extend((v,nid) for v in reversed(n.get("children") or []))
        return out
    return []


def extract(info):
    obs=[]
    truth={}
    stats=Counter()
    for nid,parent,n in native_nodes(info):
        if not isinstance(nid,int) or (parent is not None and not isinstance(parent,int)):
            raise ValueError("invalid_native_id")
        acts=parts(n)
        if len(acts)>1:
            stats["searches_in_multi_nodes"]+=sum(fields(a)[0] in SEARCH for a in acts)
        fs=retrieval(n,acts,stats)
        y=target(acts,stats)
        if y:
            truth[nid]=y
        obs.append(dict(id=nid,parent=parent,fs=fs))
    if not obs or len({o["id"] for o in obs})!=len(obs):
        raise ValueError("missing_or_duplicate_ids")
    all_files={f for r in obs for f in r["fs"]}|{v[1] for v in truth.values()}
    # Pseudonyms retain the specified SHA tie order without publishing raw paths.
    order=sorted(all_files,key=lambda p:sha(("R71-tree|"+p).encode()))
    numbers={f:i for i,f in enumerate(order,1)}
    for r in obs:
        r["fs"]=[numbers[f] for f in r["fs"]]
        r["forecast_target"]=r["id"] in truth
    return obs,{n:[typ,numbers[f]] for n,(typ,f) in truth.items()},dict(stats)


def main():
    rows=read(HERE/"cohort.json")["roster"]
    out=[]
    labels={}
    statuses=[]
    for row in rows:
        try:
            for attempt in range(3):
                try:
                    blob,head=get(S3+quote(row["key"]),row["bytes"],{"If-Match":'"'+row["etag"]+'"'})
                    break
                except OSError:
                    if attempt==2:
                        raise
                    time.sleep(.5)
            assert len(blob)==row["bytes"]
            assert (head.get("ETag",head.get("etag")) or "").strip('"')==row["etag"]
            if "-" not in row["etag"]:
                assert hashlib.md5(blob).hexdigest()==row["etag"]
            nodes,gold,stats=extract(json.loads(blob))
            out.append(dict(id=row["id"],repo=row["repo"],release=row["release"],nodes=nodes,stats=stats,sha256=sha(blob)))
            labels[row["id"]]=gold
            statuses.append([row["id"],"ok"])
        except (OSError,ValueError,TypeError,KeyError) as err:
            statuses.append([row["id"],type(err).__name__+": "+str(err)[:110]])
    save(HERE/"projection.json.gz",out)
    save(HERE/"closed-labels.json.gz",labels)
    save(HERE/"extraction-status.json",statuses)
    print("extracted",len(out),"/",len(rows))


if __name__=="__main__":
    main()
