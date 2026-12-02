"""Replay rankers and an online expert selector down each authorized parent chain."""
import argparse
from copy import deepcopy
from hashlib import sha256
import importlib.util
from pathlib import Path

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[2]
CONF=EXP/"graph_memory_round80/confidence"


def module(name, path):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


base=module("r81_read_methods",HERE.parent/"predict.py")
graph=module("r80_confidence_graph",CONF/"predict.py")
PRIORITY=("LastError","MRU","Last","Vote","MRUInRow","Correction")
ACTION=graph.SOURCE.parent/"actions.json.gz"
EXTERNAL=graph.OTHER.parent/"feedback.json.gz"
load,save,sha=base.load,base.save,base.sha


def receipt_bank():
    raw=load(ACTION)
    raw["independent"]=load(EXTERNAL)
    banks={}
    for family,b in raw.items():
        for key,a in b.items():
            u=sha256(("R77-task/"+key).encode()).hexdigest()[:24]
            if family=="codestory":
                items=((j,i,k,p) for j,i,k,p in a)
            else:
                items=((0,int(i),v[0],v[1]) for i,v in a.items())
            banks[family,u]={(j,i):p for j,i,k,p in items if k=="read"}
    return banks


def query_section(family,uid,sect,nodes,receipts,old):
    tree={n["id"]:n for n in nodes}
    out={}
    after={}
    waiting=set(tree)
    while waiting:
        ready=sorted(i for i in waiting if tree[i]["parent"] not in tree or tree[i]["parent"] in after)
        assert ready
        for i in ready:
            node=tree[i]
            parent=node["parent"]
            if parent in after:
                state,points,depth=deepcopy(after[parent])
            else:
                state,points,depth=base.Online(),dict.fromkeys(PRIORITY,0),0
            start_key,snap=state.query()
            pick=max(PRIORITY,key=points.get)
            saved=old[family,uid][sect,i]
            out[i]=dict(node=[sect,i], before=dict(points), chosen=pick, pool=snap["pool"],
                        rank=snap["rank"]|{"Leader":snap["rank"][pick]},
                        call=saved["call"],prefix=saved["prefix"],search_sha=saved["search_sha"])
            # Only now consult this node's own read; its descendants inherit the update.
            if (sect,i) in receipts:
                p=receipts[sect,i]
                for m in PRIORITY:
                    points[m]+=p in snap["rank"][m][:1]
                state.feedback.append((start_key,p))
            if node["fs"]:
                state.search_result(depth,node["fs"])
            after[i]=state,points,depth+1
            waiting.remove(i)
    # Independent strict-prefix materialization using separate rational-vote/reference logic.
    for i,rec in out.items():
        chain=[]
        p=tree[i]["parent"]
        while p in tree:
            chain.append(p)
            p=tree[p]["parent"]
        chain.reverse()
        searches,reads=[],[]
        pts=dict.fromkeys(PRIORITY,0)
        for d,k in enumerate(chain):
            if (sect,k) in receipts:
                path=receipts[sect,k]
                reads.append([3*d,3*d+1,True,path])
                for m in PRIORITY:
                    pts[m]+=path in out[k]["rank"][m][:1]
            if tree[k]["fs"]:
                searches.append([3*d,3*d+2,"list",tree[k]["fs"]])
        a = dict(searches=len(searches),completed_reads=len(reads),pool=rec["pool"],
                 list_width=len(searches[-1][3]) if searches else 0,rank=rec["rank"])
        base.strict_prefix_check(dict(search=searches,reads=reads),3*len(chain),a)
        assert pts==rec["before"] and rec["chosen"]==max(PRIORITY,key=pts.get)
        assert rec["rank"]["Leader"]==rec["rank"][rec["chosen"]]
    return [out[i] for i in sorted(out)]


def forecast(verify):
    for rel,h in load(CONF/"seal.json").items():
        assert sha(EXP/rel)==h
    old={(r["family"],r["uid"]):{tuple(v["node"]):v for v in r["rows"]}
         for r in load(CONF/"predictions.json.gz")}
    receipts=receipt_bank()
    result=[]
    for f,u,sections in graph.structural():
        rows=[]
        for j,nodes in sorted(sections.items()):
            rows+=query_section(f,u,j,nodes,receipts[f,u],old)
        assert {tuple(row["node"]) for row in rows}==old[f,u].keys()
        result.append(dict(family=f,uid=u,rows=rows))
    assert len(result)==68 and sum(len(r["rows"]) for r in result)==3298
    pred=HERE/"predictions.json.gz"
    save(pred,result,verify)
    sources=[graph.SOURCE,graph.OTHER,graph.ALIAS,graph.EXTERNAL,ACTION,EXTERNAL,
             CONF/"predict.py",CONF/"seal.json",CONF/"predictions.json.gz",HERE.parent/"predict.py",
             HERE/"predict_online.py",HERE/"PROTOCOL_RU.md",pred]
    save(HERE/"seal.json",{p.relative_to(EXP).as_posix():sha(p) for p in sources},verify)
    print("Predicted 3298 graph nodes; every expert and selector score agreed with its strict ancestor prefix.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    forecast(cli.parse_args().verify)
