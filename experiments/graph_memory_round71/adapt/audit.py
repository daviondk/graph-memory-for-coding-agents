"""Reconstruct every expert forecast from its strict event prefix without using the forecaster."""
from collections import Counter,defaultdict
from math import lcm
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
R70=HERE.parents[1]/"graph_memory_round70"


def read(p):
    p=Path(p)
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())


def inputs():
    source=R70/"focus/streams.json.gz"
    original=read(source)
    for label in ("lite","swe_agent"):
        yield label,source,{s:([(a,b,p,True) for a,b,p,_ in v["rs"]],v["ss"]) for s,v in original[label].items()}
    for label,sub in (("external","next_read_external"),("run4","next_read_replication")):
        source=HERE.parent/sub/"episodes.json.gz"
        yield label,source,{s:([(a,b,p,ok) for a,b,ok,p in v["reads"]],sorted((b,ps) for _,b,_,ps in v["search"]))
                            for s,v in read(source).items()}


def distinct(order):
    seen=set()
    result=[]
    for path in order:
        if path not in seen:
            result.append(path)
            seen.add(path)
    return result


def independently_score(active,completed,current):
    block_score=defaultdict(dict)
    weights=Counter()
    tie={}
    scale=lcm(*(len(ps) for t,ps in active))
    for t,ps in active:
        group=sum(end<t for end,_,_ in completed)
        weight=scale//len(ps)
        for i,p in enumerate(ps):
            if p==current:
                continue
            weights[p]+=weight
            block_score[group][p]=max(weight,block_score[group].get(p,0))
            tie[p]=(-t,i)
    ceilings=Counter()
    for scores in block_score.values():
        ceilings.update(scores)
    return (sorted(weights,key=lambda p:(-weights[p],*tie[p])),
            sorted(ceilings,key=lambda p:(-ceilings[p],*tie[p])))


def reconstruct(reads,searches):
    # Each row gets its own view of completions. No stateful result queue is shared with production.
    expected={}
    prior_ballots=[]
    for issued,end,returned,ok in reads:
        prior=[(t,e,p,s) for t,e,p,s in reads if t<issued]
        if any(e is None or e>=issued for _,e,_,_ in prior):
            expected[str(issued)]={"exclude":"pending_read"}
            continue
        completed=sorted((e,t,p) for t,e,p,s in prior if s and e is not None and e<issued)
        if not completed or completed[-1][2] is None:
            expected[str(issued)]={"exclude":"no_prior_complete"}
            continue
        latest,_,current=completed[-1]
        active=[(t,ps) for t,ps in searches if t<issued]
        z=int(any(t>latest for t,_ in active))
        visited=distinct(p for _,_,p in reversed(completed) if p is not None and p!=current)
        found=distinct(p for _,ps in reversed(active) for p in ps if p!=current)
        r,s=distinct(visited+found),distinct(found+visited)
        raw,cap=independently_score(active[-16:],completed,current)
        dif=[sum(d for e,ctx,d in prior_ballots if e<issued and ctx==group) for group in range(2)]
        choose=lambda delta: int(delta>0) if delta else z
        rules=dict(gate=z,adaptive=choose(dif[z]),pooled=choose(sum(dif)))
        o=dict(read_first=r,search_first=s,search_mru=found,vote_sum=raw,vote_cap=cap,
               **{name:(s if flag else r) for name,flag in rules.items()})
        expected[str(issued)]=dict(z=z,current=current,rules=rules,differences=dif,orders=o)
        if ok and end is not None and returned is not None and returned!=current:
            delta=int(returned in s[:3])-int(returned in r[:3])
            prior_ballots.append((end,z,delta))
    return expected


def main(verify):
    results={}
    for name,source,bank in inputs():
        outcomes=HERE/(name+".json.gz")
        known=read(outcomes)
        assert known.keys()==bank.keys()
        counts=Counter(sessions=len(bank))
        for sid,(reads,searches) in bank.items():
            independently=reconstruct(reads,searches)
            assert independently.keys()==known[sid].keys()
            for step,row in independently.items():
                assert row==known[sid][step],(name,sid,step)
                counts["calls"]+=1
                if "exclude" in row:
                    counts[row["exclude"]]+=1
                else:
                    counts["forecasts"]+=1
                    counts["ordered_lists"]+=len(row["orders"])
                    counts["nonzero_conditional_margin"]+=bool(row["differences"][row["z"]])
                    counts["adaptive_differs_from_gate"]+=row["rules"]["adaptive"]!=row["rules"]["gate"]
        results[name]=dict(counts,source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                           forecast_sha256=hashlib.sha256(outcomes.read_bytes()).hexdigest())
    path=HERE/"audit.json"
    if verify:
        assert read(path)==results
    else:
        path.write_text(json.dumps(results,sort_keys=True,indent=2)+"\n",encoding="utf-8",newline="\n")
    print({k:(v["calls"],v["forecasts"],v["ordered_lists"]) for k,v in results.items()})


if __name__=="__main__":
    main("--verify" in sys.argv)
