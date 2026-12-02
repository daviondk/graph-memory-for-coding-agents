"""Only R77-permitted, anonymous archive projections; each request precedes the current node's search."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import gzip
import json

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[2]
BASE=EXP/"graph_memory_round77/imports"
OLD=EXP/"graph_memory_round73/robust_external"
TRANSFER=EXP/"graph_memory_round73/online"


def read(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def hash_file(path):
    return sha256(path.read_bytes()).hexdigest()


def task_id(key):
    return sha256(("R77-task/"+key).encode()).hexdigest()[:24]


def sources():
    old=read(BASE/"seal.json")
    transfer=read(BASE/"multiread/seal.json")
    files={}
    for root,manifest,names in (
        (OLD,old["legacy"],["sources.json.gz","actions.json.gz"]),
        (TRANSFER,transfer["independent"],["trees.json.gz","feedback.json.gz"]),
        (BASE,old["local"],["aliases.json.gz"]),
        (BASE/"multiread",transfer["local"],["external-aliases.json.gz"])):
        for name in names:
            path=root/name
            actual=hash_file(path)
            assert manifest[name]==actual
            files[path.relative_to(EXP).as_posix()]=actual
    return files


def path_for(family,src):
    if family=="codestory":
        for j,sec in enumerate(src["sections"]):
            if sec["align"] and sec["first"]:
                nodes={r["id"]:r for r in sec["nodes"]}
                chain=[nodes[i] for i in sec["first"]]
                if all(n["fully_observed"] for n in chain):
                    return j,chain
        return None,[]
    children=defaultdict(list)
    for n in src["nodes"]:
        children[n["parent"]].append(n)
    chain=[];parent=None
    while children[parent]:
        n=min(children[parent],key=lambda x:x["id"])
        assert n["id"] not in {v["id"] for v in chain}
        chain.append(n)
        parent=n["id"]
    return 0,chain


def panel():
    sources()
    allow=read(BASE/"aliases.json.gz")
    allow["independent"]=read(BASE/"multiread/external-aliases.json.gz")
    raw=read(OLD/"sources.json.gz")
    feedback=read(OLD/"actions.json.gz")
    raw["independent"]=read(TRANSFER/"trees.json.gz")
    feedback["independent"]=read(TRANSFER/"feedback.json.gz")
    out={};excluded=[]
    for fam,bank in allow.items():
        seen=set()
        for src in raw[fam]:
            key=src["id"];uid=task_id(key)
            if uid not in bank:continue
            assert uid not in seen;seen.add(uid)
            meta=bank[uid]
            assert meta["trace_status"]=="ok" and (src.get("raw_sha256") or src.get("sha"))==meta["trace_sha256"]
            sec,chain=path_for(fam,src)
            if sec is None:
                excluded.append([fam,uid,"no_aligned_observed_chain"])
                continue
            assert all(b["parent"]==a["id"] for a,b in zip(chain,chain[1:]))
            if fam=="codestory":
                actions={i:(k,p) for j,i,k,p in feedback[fam][key] if j==sec}
            else:
                actions={int(i):v for i,v in feedback[fam][key].items()}
            counts={"confirmed_edits":0,"cut_at_next_search":0,"nodes":0,"shared_node_read_search":0}
            ops=[];included_nodes=[];nsearch=0
            for node in chain:
                i=node["id"]
                action=actions.get(i); search=node["fs"]
                counts["nodes"]+=1
                included_nodes.append(i)
                if action:
                    label,p=action
                    assert 1<=p<=len(meta["alias"])
                    if label=="read":
                        ops.append(["r",p]);counts["shared_node_read_search"]+=bool(search)
                    else:
                        assert label=="edit"
                        counts["confirmed_edits"]+=1
                if search:
                    if nsearch==10:
                        counts["cut_at_next_search"]=1
                        break
                    assert len(search)==len(set(search)) and all(1<=p<=len(meta["alias"]) for p in search)
                    ops.append(["w",search]);nsearch+=1
            out[fam,uid]=dict(ops=ops,section=sec,nodes=included_nodes,counts=counts)
        assert seen==set(bank)
    assert len(allow["moatless"])==26 and len(allow["codestory"])==28 and len(allow["independent"])==14
    return out,excluded
