"""Fit no parameters. Build project-ordinal path incidence from immutable historical projections."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import gzip
from itertools import combinations
import json
from pathlib import Path
from random import Random

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
R74=EXP/"graph_memory_round74"
INPUTS={k:R74/k for k in ("official/history-ledger.json.gz","official/predictions.json.gz",
        "retention/feedback.json.gz","holdout/feedback.json.gz")}
INPUTS["receipts"]=EXP/"graph_memory_round80/receipts/predictions.json.gz"
ARMS=("Frequency","Recent2","Cover","Attract","AnchorOnly","TailCover","TailCount","ShuffleCover")

def digest(b):
    return sha256(b if isinstance(b,bytes) else b.encode()).hexdigest()

def read(path):
    body=path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)

def save(name,value,verify):
    path=HERE/name
    data=(json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(",",":"))+"\n").encode()
    if verify:
        old=path.read_bytes()
        assert (gzip.decompress(old) if path.suffix==".gz" else old)==data,name
    else:
        with path.open("xb") as f:
            f.write(gzip.compress(data,mtime=0) if path.suffix==".gz" else data)

def history():
    ledger={sid:(repo,status) for repo,sid,status in read(INPUTS["official/history-ledger.json.gz"])["rows"]}
    allowed={"submitted","unsubmitted","no-production"}
    by_repo=defaultdict(list)
    used=set()
    unique=set()
    for f in ("retention/feedback.json.gz","holdout/feedback.json.gz"):
        for sid,paths,_ in read(INPUTS[f]):
            repo,status=ledger[sid]
            number=int(sid.rsplit("-",1)[1])
            assert status in allowed and (not paths or status=="submitted")
            assert len(paths)==len(set(paths)) and sid not in used and (repo,number) not in unique
            used.add(sid)
            unique.add((repo,number))
            by_repo[repo].append((number,sorted(paths)))
    assert len(ledger)==2449 and len(used)==2399 and used=={sid for sid,(_,s) in ledger.items() if s in allowed}
    for records in by_repo.values():
        records.sort()
    return by_repo,ledger

def shuffled(sets,uid,panel):
    edges=sorted((pr,path) for path,rows in sets.items() for pr in rows)
    graph=set(edges)
    original=graph.copy()
    rng=Random(int(digest("R81|"+panel+"|"+uid)[:16],16))
    swaps=0
    for _ in range(10*len(edges)):
        if len(edges)<2:
            continue
        i,j=rng.sample(range(len(edges)),2)
        a,x=edges[i]
        b,y=edges[j]
        if a==b or x==y or (a,y) in graph or (b,x) in graph:
            continue
        graph.difference_update((edges[i],edges[j]))
        edges[i],edges[j]=(a,y),(b,x)
        graph.update((edges[i],edges[j]))
        swaps+=1
    out={p:set() for p in sets}
    for pr,p in graph:
        out[p].add(pr)
    assert {p:len(s) for p,s in out.items()}=={p:len(s) for p,s in sets.items()}
    assert Counter(pr for pr,p in graph)==Counter(pr for pr,p in original)
    return out,dict(edges=len(edges),proposals=10*len(edges),
                    swaps=swaps,reassigned_edges=len(graph-original))

def select(uid,panel,pool,anchor,k,state):
    sets={p:set(state[p]) for p in pool}
    null,null_stats=shuffled(sets,uid,panel)
    freq=sorted(pool,key=lambda p:-len(sets[p]))
    tails={p:sorted(sets[p],reverse=True)[:2] for p in pool}
    candidates=[p for p in freq if p!=anchor]
    arms={arm:[] for arm in ARMS}
    ncomb=0
    if k:
        recent=sorted(candidates,key=lambda p:(tails[p]+[-1,-1])[:2],reverse=True)
        arms["Frequency"]=[anchor]+candidates[:k-1]
        recent_set=set(recent[:k-1])
        arms["Recent2"]=[anchor]+[p for p in candidates if p in recent_set]
        best={}
        for subset in combinations(candidates,k-1):
            ncomb+=1
            slate=(anchor,)+subset
            all_sets=[sets[p] for p in slate]
            score=dict(Cover=len(set.union(*all_sets)),
                       Attract=sum(len(sets[a]&sets[b]) for a,b in combinations(slate,2)),
                       AnchorOnly=sum(len(sets[p]-sets[anchor]) for p in subset),
                       TailCover=len({pr for p in slate for pr in tails[p]}),
                       TailCount=sum(len(tails[p]) for p in slate),
                       ShuffleCover=len(set.union(*(null[p] for p in slate))))
            tie=sum(map(len,all_sets))
            for arm,v in score.items():
                # combinations is already lexicographic in Frequency positions.
                if arm not in best or (v,tie)>best[arm]:
                    best[arm]=(v,tie)
                    arms[arm]=list(slate)
    assert all(len(set(a))==len(a)==k and (not k or a[0]==anchor) for a in arms.values())
    return dict(pool=pool,arms=arms,combinations=ncomb,shuffle=null_stats,
                incident_edges=sum(map(len,sets.values())),tail_edges=sum(map(len,tails.values())))

def run(verify):
    by_repo,ledger=history()
    old={digest(r["id"])[:16]:r for r in read(INPUTS["official/predictions.json.gz"])["rows"]}
    cards=read(INPUTS["receipts"])["rows"]
    assert len(old)==len(cards)==111 and all(t["id"] not in ledger for t in old.values())
    rows=[]
    for base in sorted(cards,key=lambda r:r["id"]):
        uid=base["id"]
        target=old[uid]
        repo=target["repo"]
        assert digest(repo)[:16]==base["repo"]
        stop=int(target["id"].rsplit("-",1)[1])
        previous=[paths for number,paths in by_repo[repo] if number<stop]
        assert all(paths==sorted(set(paths)) for paths in previous)
        state=defaultdict(list)
        edges=Counter()
        for pr,paths in enumerate(previous,1):
            for path in paths:
                state[path].append(pr)
            edges.update(combinations(paths,2))
        assert set(state)==set(target["pool"])
        cap=min(3,len(base["pool"]))
        anchor=base["arms"]["History"][0] if cap else None
        pool=base["pool"]
        assert len(pool)==len(set(pool))
        neighbors=sorted({b if a==anchor else a for a,b in edges if anchor in (a,b)})
        frontier=pool+sorted(set(neighbors)-set(pool))
        local_state={p:state.get(p,[]) for p in frontier}
        panels={}
        for name,candidates in (("card",pool),("frontier",frontier)):
            panels[name]=select(uid,name,candidates,anchor,cap,local_state)
        assert panels["card"]["arms"]["Frequency"]==base["arms"]["History"]
        rows.append(dict(id=uid,repo=base["repo"],anchor=anchor,slots=cap,
            state=local_state,panels=panels,
            writer=dict(pr_records=len(previous),nonempty_prs=sum(map(bool,previous)),unique_paths=len(state),
                incidences=sum(map(len,state.values())),tail_incidences=sum(min(2,len(ls)) for ls in state.values()),
                unique_pairs=len(edges),pair_visits=sum(edges.values()),anchor_neighbors=len(neighbors))))
    full=Counter()
    for records in by_repo.values():
        states=defaultdict(list)
        pairs=Counter()
        for pr,paths in records:
            for path in paths:
                states[path].append(pr)
            pairs.update(combinations(paths,2))
        full.update(pr_records=len(records),nonempty_prs=sum(bool(paths) for _,paths in records),
                    unique_paths=len(states),incidences=sum(map(len,states.values())),
                    tail_incidences=sum(min(2,len(v)) for v in states.values()),
                    unique_pairs=len(pairs),pair_visits=sum(pairs.values()))
    assert sum(r["slots"] for r in rows)==271
    save("predictions.json.gz",dict(rows=rows,writer_full=full),verify)
    paths=[*INPUTS.values(),HERE/"predict.py",HERE/"PROTOCOL_RU.md",HERE/"predictions.json.gz"]
    save("seal.json",{p.relative_to(EXP).as_posix():digest(p.read_bytes()) for p in paths},verify)
    print(len(rows),"targets, 271 slots, both scopes; frozen predictions match" if verify else "targets sealed")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    run(cli.parse_args().verify)
