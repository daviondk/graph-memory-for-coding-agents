"""Independent forward DFS and integer-scaled vote replay using only the public projection."""
import gzip
import json
import math
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
from prepare import HERE,save,verify_mode


def derive(records,ids):
    weights=math.lcm(*(len(records[i]) for i in ids))
    votes=Counter()
    best={}
    sources=defaultdict(list)
    for i in sorted(ids):
        for j,f in enumerate(records[i],1):
            votes[f]+=weights//len(records[i])
            sources[f].append(i)
            best[f]=min(j,best.get(f,j))
    order=sorted(votes,key=lambda f:(votes[f],-best[f],-f),reverse=True)
    truth=[]
    for f in order:
        gcd=math.gcd(votes[f],weights)
        a,b=votes[f]//gcd,weights//gcd
        truth.append(dict(file=f,sources=sources[f],score=str(a) if b==1 else f"{a}/{b}",position=best[f]))
    return truth


def main():
    raw=json.loads(gzip.decompress((HERE/"projection.json.gz").read_bytes()))
    frozen=json.loads((HERE/"results.json").read_bytes())
    all_nodes={s["id"]:s for s in raw["states"]}
    edges=defaultdict(list)
    for n,r in all_nodes.items():
        edges[r["parent"]].append(n)
    root,=edges[None]
    seen=set()
    obs={}
    queries={}
    def dfs(n,path,origins):
        assert n not in seen
        seen.add(n)
        path=[*path,n]
        s=all_nodes[n]
        if s["explicit_spans"]:
            positions={}
            for offset,(rank,file) in enumerate(s["explicit_spans"]):
                positions[file]=min(positions.get(file,(rank,offset)),(rank,offset))
            ids=tuple(sorted(positions,key=positions.get))
            if ids not in [obs[k] for k in origins]:
                obs[n]=ids
                origins=[*origins,n]
        if not edges[n]:
            queries[n]=(path,origins)
        for c in edges[n]:
            dfs(c,path,origins)
    dfs(root,[],[])
    assert set(map(int,frozen["invalid"]))==all_nodes.keys()-seen
    assert {q["leaf"] for q in frozen["leaves"]}==queries.keys()
    full=derive(obs,sorted(obs))
    assert frozen["flat"]==full
    top=[x["file"] for x in full[:3]]
    for q in frozen["leaves"]:
        path,ids=queries[q["leaf"]]
        local=derive(obs,ids)
        assert q["ancestry"]==path and q["sources"]==ids and q["local_ranking"]==local
        assert q["foreign_top3"]==[p for p in top if not any(p in obs[k] for k in ids)]
        assert q["own_top3_displaced"]==[c["file"] for c in local[:3] if c["file"] not in top]
        assert q["top3_own_with_foreign_support"]==[v["file"] for v in full[:3] if set(v["sources"])&set(ids) and set(v["sources"])-set(ids)]
    save(HERE/"verification.json",dict(rooted_states=len(seen),leaves=len(queries),sources=len(obs),
                                      checked_full_and_active_orders=1+len(queries),passed=True,
                                      projection_sha256=sha256((HERE/"projection.json.gz").read_bytes()).hexdigest(),
                                      results_sha256=sha256((HERE/"results.json").read_bytes()).hexdigest()),verify_mode())


if __name__=="__main__":
    main()
