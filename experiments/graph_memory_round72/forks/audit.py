"""Independently replay file origins, topological eligibility, rank ties and confirmed hits."""
from collections import Counter
from fractions import Fraction
import gzip
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
SHARDS={"actions":("observations.json.gz","closed-labels.json.gz"),"registers":("sources.json.gz","observed-actions.json.gz")}
POLICIES=["touch_touch_last","search_vote"]


def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def state(sequence,metadata,labels,method):
    actions=[]
    search=[]
    used=set()
    evidence=0
    for j in sequence:
        files=tuple(metadata[j]["fs"])
        if files:
            evidence+=1
            if files not in used:
                search.append(files)
                used.add(files)
        if method==0 and str(j) in labels:
            evidence+=1
            actions.append(labels[str(j)][1])
    votes=Counter()
    best={}
    for files in search:
        for i,p in enumerate(files):
            votes[p]+=Fraction(1,len(files))
            best[p]=min(best.get(p,i),i)
    voted=sorted(votes,key=lambda p:(-votes[p],best[p],p))
    pool=set(voted)|set(actions)
    if method==1:
        return voted[:3],pool,evidence
    recent=list(dict.fromkeys(reversed(actions)))
    head=list(search[-1]) if search else []
    backup=list(dict.fromkeys(recent+head+voted))
    chosen=[]
    for slot in (recent,recent,head):
        for f in (*slot,*backup):
            if f not in chosen:
                chosen.append(f)
                break
    return chosen,pool,evidence


def main(verify):
    archived=read(HERE/"predictions.json.gz")
    report=read(HERE/"results.json")
    stats=Counter()
    for shard,(corpus,labelsfile) in SHARDS.items():
        labels=read(HERE.parent/shard/labelsfile)
        totals={m:Counter() for m in POLICIES}
        structural=Counter()
        for rec in read(HERE.parent/shard/corpus):
            actual=archived[shard][rec["id"]]
            rows={v["node"]:v for v in actual["rows"]}
            meta={n["id"]:n for n in rec["nodes"]}
            ids=list(meta)
            ys=labels[rec["id"]]
            def ancestry(b):
                seen=set()
                while b in meta and b not in seen:
                    seen.add(b)
                    b=meta[b]["parent"]
                return seen,b
            assert len({i for i in ids if meta[i]["parent"] is None})==1
            parents={i:ancestry(i) for i in ids}
            valid=[i for i in ids if parents[i][1] is None]
            assert set(valid)==set(rows)
            topo=all(meta[i]["parent"] is None or valid.index(meta[i]["parent"])<valid.index(i) for i in valid)
            assert topo==actual["topological"]
            side_case=False
            for i in valid:
                anc=sorted(parents[i][0]-{i},key=lambda j:len(parents[j][0]))
                later={j for j in valid if j!=i and i in parents[j][0]}
                assert rows[i]["leaf"]==(not later)
                if topo and valid.index(i)>len(anc):
                    structural["previous_sibling_nodes"]+=1
                    structural["previous_sibling_leaves"]+=not later
                    structural["previous_sibling_confirmed"]+=str(i) in ys
                    side_case=True
                for mode in ("pred","ui"):
                    if mode=="pred" and not topo:
                        assert rows[i][mode] is None
                        continue
                    own=anc if mode=="pred" else [*anc,i]
                    pool=valid[:valid.index(i)] if mode=="pred" else valid
                    outside=[j for j in pool if j not in own]
                    side=[j for j in outside if j not in later]
                    desc=[j for j in outside if j in later]
                    if mode=="pred":
                        assert i not in pool and i not in own and not desc
                    for k,m in enumerate(POLICIES):
                        o=rows[i][mode][m]
                        a,A,_=state(own,meta,ys,k)
                        b,B,_=state(pool,meta,ys,k)
                        _,S,s=state(side,meta,ys,k)
                        _,D,d=state(desc,meta,ys,k)
                        provenance={p:int(p in A)+2*int(p in S)+4*int(p in D) for p in B}
                        assert o==dict(local=a,flat=b,side_events=s,desc_events=d,local_pool=len(A),flat_pool=len(B),
                                       side_only_pool=len(S-A-D),shared_local_side=len(A&S),outside_pool=len(B-A),
                                       added=[[p,provenance[p]] for p in b if p not in a],flat_origins=[provenance[p] for p in b])
                        stats["checked_rank_pairs_and_origins"]+=1
                        if mode=="pred" and str(i) in ys:
                            y=ys[str(i)][1]
                            totals[m].update(n=1,local_h3=y in a,flat_h3=y in b,
                                             wins=y in b and y not in a,losses=y in a and y not in b)
                stats["valid_nodes"]+=1
            structural["tasks_with_previous_sibling"]+=side_case
        assert all(v==report[shard]["summary"][k] for k,v in structural.items())
        for m,c in totals.items():
            ref=report[shard]["methods"][m]["pred"]["confirmed"]
            assert all(ref[n]==v for n,v in c.items())
            stats["matched_quality_aggregates"]+=len(c)
    data=(json.dumps(dict(stats),indent=2,sort_keys=True)+"\n").encode()
    file=HERE/"audit.json"
    if verify:
        assert data==file.read_bytes()
    else:
        file.write_bytes(data)
    print(dict(stats))


if __name__=="__main__":
    main("--verify" in sys.argv)
