"""Verify chronological donor ancestry using pinned calendar roots and metadata-only Git comparisons."""
import argparse
from collections import Counter, defaultdict, deque
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parents[2]))
from forecast import canonical, read_json, verified_rows

PARENT=ROOT.parent


def metadata(repo,older,target):
    # GitHub documents that changed file details occur on the first page only.
    route=f"https://api.github.com/repos/{repo}/compare/{older}...{target}?per_page=1&page=2"
    req=urllib.request.Request(route,headers={"Accept":"application/vnd.github+json","User-Agent":"graph-memory-public-ancestry"})
    try:
        with urllib.request.urlopen(req,timeout=18) as res:
            body=res.read()
    except urllib.error.HTTPError as error:
        return {"error":f"HTTP {error.code}"}
    except OSError as error:
        return {"error":type(error).__name__}
    data=json.loads(body)
    assert not data.get("files") and data["base_commit"]["sha"]==older
    return {"base":data["base_commit"]["sha"],"merge_base":data["merge_base_commit"]["sha"],
            "status":data["status"],"ahead_by":data["ahead_by"],"behind_by":data["behind_by"],
            "response_sha256":sha256(body).hexdigest()}


def chain(graph,x,y):
    if x==y:
        return [x]
    parents={x:None}
    todo=deque([x])
    while todo:
        here=todo.popleft()
        for v in sorted(graph.get(here,())):
            if v not in parents:
                parents[v]=here
                if v==y:
                    path=[y]
                    while path[-1]!=x:
                        path.append(parents[path[-1]])
                    return path[::-1]
                todo.append(v)
    return None


def build(verify):
    calendar=read_json(PARENT/"calendar.json")
    groups=defaultdict(list)
    for r in calendar["rows"]:
        assert r["timestamp"]
        groups[r["repo"]].append(r)
    old=read_json(ROOT/"ancestry.json") if verify else {}
    stored={(x["repo"],x["source"],x["target"]):x["record"] for x in old.get("requests",[])}
    proofs=[]
    requests=[]
    for repo,group in sorted(groups.items()):
        group.sort(key=lambda r:(r["timestamp"],r["id"]))
        graph=defaultdict(set)
        for r in group:
            graph[r["base"]].add(r["fix"])
        pairs=[(j-i,group[i],group[j]) for i in range(len(group)) for j in range(i+1,len(group))
               if group[i]["timestamp"]<group[j]["timestamp"]]
        pairs.sort(key=lambda z:(z[0],z[1]["id"],z[2]["id"]))
        direct={}
        quota_exhausted=False
        for distance,src,dst in pairs:
            a,b=src["fix"],dst["base"]
            if chain(graph,a,b) or (a,b) in direct:
                continue
            k=(repo,a,b)
            if verify:
                rec=stored[k]
            elif quota_exhausted:
                rec={"error":"public API quota or temporary denial"}
            else:
                rec=metadata(repo,a,b)
                quota_exhausted=rec.get("error") in ("HTTP 403","HTTP 429")
            direct[a,b]=rec
            requests.append({"repo":repo,"source":a,"target":b,"record":rec})
            if "error" in rec:
                continue
            assert rec["base"]==a and len(rec["response_sha256"])==64
            status,merge=rec["status"],rec["merge_base"]
            if status in ("ahead","identical"):
                assert merge==a and rec["behind_by"]==0 and (a==b)==(status=="identical")
                graph[a].add(b)
            elif status=="behind":
                assert merge==b and rec["ahead_by"]==0 and rec["behind_by"]>0
                graph[b].add(a)
            else:
                assert status=="diverged" and merge not in (a,b) and min(rec["ahead_by"],rec["behind_by"])>0
                graph[merge].update((a,b))
        for _,src,dst in pairs:
            a,b=src["fix"],dst["base"]
            path=chain(graph,a,b)
            rec=direct.get((a,b),{})
            if path:
                assert rec.get("status") not in ("behind","diverged")
                status="yes"
                proof=("identity" if a==b else "direct" if rec.get("status")=="ahead" else "path")
            elif rec.get("status") in ("behind","diverged"):
                status,proof="no",rec["status"]
            else:
                status,proof="unknown",rec.get("error","unavailable")
            proofs.append({"repo":repo,"donor":src["id"],"target":dst["id"],"value":status,"proof":proof,
                           **({"path":path} if path else {})})
    ancestry={"calendar_sha256":sha256((PARENT/"calendar.json").read_bytes()).hexdigest(),"requests":requests,"proofs":proofs}
    if verify:
        assert ancestry==old
    lookup={(p["repo"],p["donor"],p["target"]):p["value"] for p in proofs}
    data=verified_rows(PARENT,"predictions.jsonl.gz","prediction_manifest.json","prediction_jsonl_sha256")
    by=defaultdict(dict)
    for r in data:
        by[r["repo"]][r["index"]]=r["id"]
    masks={}
    for repo,orders in by.items():
        for i,k in orders.items():
            vals=[(j,lookup.get((repo,x,k))) for j,x in orders.items()]
            masks[repo,k]=(sum(1<<j for j,v in vals if v=="yes"),sum(1<<j for j,v in vals if v=="unknown"))
    out=[]
    for r in data:
        yes,unk=masks[r["repo"],r["id"]]
        bounds={key:[bool(yes&r[field]),bool((yes|unk)&r[field])] for key,field in (("edge","edge_mask"),("pop","seen_mask"))}
        for key,(low,high) in bounds.items():
            assert low<=high<=r["time"][key]
        out.append({k:r[k] for k in ("repo","method","run","id")}|{"bounds":bounds})
    blob=canonical(out)
    info={"prediction_jsonl_sha256":sha256(blob).hexdigest(),"rows":len(out),"pair_counts":dict(Counter(p["value"] for p in proofs)),
          "proof_counts":dict(Counter(p["proof"] for p in proofs)),"chains_checked":sum("path" in p for p in proofs),
          "fully_determined_decisions":sum(all(l==h for l,h in r["bounds"].values()) for r in out)}
    if verify:
        assert canonical(verified_rows(ROOT,"predictions.jsonl.gz","prediction_manifest.json","prediction_jsonl_sha256"))==blob
        assert info==read_json(ROOT/"prediction_manifest.json")
        print("Verified",len(proofs),"signed-time pairs and",len(out),"bounded decisions.")
    else:
        (ROOT/"ancestry.json").write_text(json.dumps(ancestry,separators=(",",":"))+"\n",encoding="utf-8")
        (ROOT/"predictions.jsonl.gz").write_bytes(gzip.compress(blob,mtime=0))
        (ROOT/"prediction_manifest.json").write_text(json.dumps(info,indent=2)+"\n",encoding="utf-8")
        print(info,flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    build(p.parse_args().verify)
