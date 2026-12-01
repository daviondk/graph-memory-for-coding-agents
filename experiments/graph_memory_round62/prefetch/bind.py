"""Bind only forecastable addresses and observed demands; bodies are never interpreted."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1,sha256
import json
from pathlib import Path
import sys
import time
from urllib.error import HTTPError,URLError
from urllib.parse import quote
from shared import EXP,HERE,digest,dump,get,read

R57=EXP/"graph_memory_round57/agent_trace"
R61=EXP/"graph_memory_round61/search_memory"
CACHE=Path("D:/CodexResearch/x20-anchor-transfer")
sys.path.insert(0,str(R61))
from project import search_paths
from common import SEARCH


def project():
    old=read(R61/"events.json.gz")
    cohorts=read(EXP/"graph_memory_round16/anchor_transfer/cohort.json")["tasks"]
    prefix=read(R57/"prefixes.json.gz")
    hashes={(r["issue"],r["actor"]):r["sha256"] for r in read(R57/"sources.json")["sources"]}
    refs, streams={},[]
    for known,tr in zip(old,prefix,strict=True):
        issue,repo,actor=tr["issue"],tr["repo"],tr["actor"]
        assert (issue,actor)==(known["issue"],known["actor"])
        path=CACHE/"trajectories"/actor/(issue+".json")
        assert digest(path)==hashes[issue,actor]
        steps=json.loads(path.read_bytes())["trajectory"]
        base=cohorts[issue]["base_commit"]
        names, need, current={},set(),None
        for obs,step,event in zip(tr["events"],steps,known["events"],strict=True):
            if obs[0] in SEARCH:
                items=search_paths(step,obs[0],repo,Counter())
                ids=[names.setdefault(p,len(names)) for p in items]
                assert ids==event[1]
                for i in [i for i in ids if i!=current][:1]+[i for i in ids if i!=current][-1:]:
                    need.add(i)
            elif len(obs)==3:
                current=names.setdefault(obs[1],len(names))
                assert current==event[1]
                need.add(current)
        inv={i:p for p,i in names.items()}
        address={}
        for i in sorted(need):
            p=inv[i]
            key=f"{repo}/{base}/{p}"
            refs[key]=(repo,base,p)
            address[i]=key
        streams.append(dict(issue=issue,actor=actor,repo=repo,events=known["events"],address=address))
    return refs,streams


def retrieve(item):
    key,(repo,base,path)=item
    uri=f"https://raw.githubusercontent.com/{repo}/{base}/{quote(path,safe='/')}"
    local=CACHE/"base"/sha256(uri.encode()).hexdigest()
    if local.is_file():
        blob=local.read_bytes()
        source="old_cache"
    else:
        for attempt in range(4):
            try:
                blob=get(uri)
                source="raw_pinned"
                break
            except HTTPError as err:
                if err.code==404:
                    return key,dict(status="missing",uri=uri)
                if err.code not in (429,500,502,503,504) or attempt==3: raise
            except (TimeoutError,URLError):
                if attempt==3: raise
            time.sleep(2**attempt)
    return key,dict(status="present",size=len(blob),sha256=sha256(blob).hexdigest(),
                    oid=sha1(f"blob {len(blob)}\0".encode()+blob).hexdigest(),source=source,uri=uri)


def main():
    refs,streams=project()
    print("Binding",len(refs),"distinct requested addresses",flush=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        bindings=dict(pool.map(retrieve,sorted(refs.items())))
    audits={}
    for repo,base in sorted({(r[0],r[1]) for r in refs.values() if r[0]=="sphinx-doc/sphinx"}):
        uri=f"https://api.github.com/repos/{repo}/git/trees/{base}?recursive=1"
        tree=json.loads(get(uri))
        assert not tree["truncated"]
        files={v["path"]:v for v in tree["tree"] if v["type"]=="blob"}
        checked=Counter()
        for key,(r,b,p) in refs.items():
            if (r,b)!=(repo,base):continue
            val=bindings[key]
            if p not in files: assert val["status"]=="missing"
            else: assert (val["oid"],val["size"])==(files[p]["sha"],files[p]["size"])
            checked[val["status"]]+=1
        audits[base]=dict(uri=uri,checks=checked)
    dump("bindings.json.gz",bindings)
    dump("streams.json.gz",streams)
    dump("source.json",dict(files=len(refs),sphinx_git_tree=audits,
         input_hashes={p.name:digest(p) for p in [R57/"sources.json",R57/"prefixes.json.gz",R61/"events.json.gz",HERE/"PROTOCOL.md"]},
         status=Counter(b["status"] for b in bindings.values()),origin=Counter(b.get("source","http_404") for b in bindings.values())))


if __name__=="__main__":
    main()
