"""Freeze local, serialized-prefix and completed-tree UI ranks from the saved anonymized projections."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
sys.path.insert(0,str(ROUND/"actions"))
from model import apply,queues

POLICIES=("touch_touch_last","search_vote")
PANELS={"actions":("observations.json.gz","closed-labels.json.gz"),"registers":("sources.json.gz","observed-actions.json.gz")}


def load(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def store(p,value,verify):
    value=(json.dumps(value,sort_keys=True,indent=None if p.suffix==".gz" else 2,ensure_ascii=False)+"\n").encode()
    if verify:
        assert (gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())==value
    else:
        p.write_bytes(gzip.compress(value,mtime=0) if p.suffix==".gz" else value)


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def topology(nodes):
    by={n["id"]:n for n in nodes}
    if len(by)!=len(nodes):
        return {},False,"duplicate"
    roots=[n["id"] for n in nodes if n["parent"] is None]
    if len(roots)!=1:
        return {},False,"multiple_or_missing_roots"
    chain={}
    for i in by:
        path=[]
        j=i
        while j in by and j not in path:
            path.append(j)
            j=by[j]["parent"]
        if j is None:
            chain[i]=list(reversed(path))
    index={n["id"]:idx for idx,n in enumerate(nodes)}
    ordered=all(all(index[j]<index[i] for j in path[:-1]) for i,path in chain.items())
    return chain,ordered,"ok" if len(chain)==len(by) else "partially_unrooted"


def history(ids,by,feedback,exclude=None):
    if exclude is not None:
        assert exclude not in ids
    return [(by[j]["fs"],*feedback.get(str(j),[None,None])) for j in ids]


def ranking(items):
    pool,backup=queues(items)
    return (apply((pool,backup),[0,0,3]),pool[4][:3])


def signals(items,policy):
    records=0
    files=set()
    for fs,kind,path in items:
        records+=bool(fs)
        files.update(fs)
        if policy==0 and kind:
            records+=1
            files.add(path)
    return records,files


def compare(own,flat,side,desc):
    before=ranking(own)
    after=ranking(flat)
    out={}
    for k,m in enumerate(POLICIES):
        _,a=signals(own,k)
        s,b=signals(side,k)
        d,c=signals(desc,k)
        _,full=signals(flat,k)
        assert full==a|b|c
        added=[f for f in after[k] if f not in before[k]]
        # Bits 1,2,4 distinguish own prior, incomparable branch and future same-branch descendants.
        def provenance(f):
            return int(f in a)+2*int(f in b)+4*int(f in c)
        out[m]=dict(local=before[k],flat=after[k],side_events=s,desc_events=d,
                    local_pool=len(a),flat_pool=len(full),side_only_pool=len(b-a-c),
                    shared_local_side=len(a&b),outside_pool=len(full-a),
                    added=[[f,provenance(f)] for f in added],
                    flat_origins=[provenance(f) for f in after[k]])
    return out


def one(src,feedback):
    nodes=src["nodes"]
    by={n["id"]:n for n in nodes}
    chains,ordered,reason=topology(nodes)
    fields=sorted({key for n in nodes for key in n})
    has_time=[k for k in fields if any(t in k.lower() for t in ("time","start","complet","timestamp","finish","end"))]
    if has_time:
        raise ValueError("Unexpected timing fields require an availability review: "+str(has_time))
    valid=[n["id"] for n in nodes if n["id"] in chains]
    index={j:i for i,j in enumerate(valid)}
    children=Counter(by[j]["parent"] for j in valid)
    out=[]
    for i in valid:
        own=chains[i]
        record=dict(node=i,leaf=not bool(children[i]))
        orthogonal={j for j in valid if j not in own and i not in chains[j]}
        future=[j for j in valid if j not in own and j not in orthogonal]
        if ordered:
            serialized=valid[:index[i]]
            assert set(own[:-1])<=set(serialized)
            side=[j for j in serialized if j not in own]
            assert set(side)<=orthogonal
            # This construction cannot consult i: only already serialized or strict parent keys are requested.
            def known(ids):
                return history(ids,by,feedback,exclude=i)
            record["pred"]=compare(known(own[:-1]),known(serialized),known(side),[])
        else:
            record["pred"]=None
        own_ui=history(own,by,feedback)
        side_ui=history([j for j in valid if j in orthogonal],by,feedback)
        # Irreversible separation: these orders are stored only under UI and never scored against current labels.
        record["ui"]=compare(own_ui,history(valid,by,feedback),side_ui,history(future,by,feedback))
        out.append(record)
    return dict(rows=out,topological=ordered,topology=reason,valid_nodes=len(valid),raw_nodes=len(nodes),
                leaves=sum(not children[j] for j in valid),branchpoints=sum(children[j]>1 for j in valid),
                node_fields=fields,observed_timing_fields=has_time,repo=src["repo"],release=src["release"])


def main(verify):
    out={}
    inputs={}
    for name,(obs,targets) in PANELS.items():
        folder=ROUND/name
        seal=load(folder/"seal.json")
        relevant=[obs,targets,"roster.json.gz","access.json"]
        for n in relevant:
            assert digest(folder/n)==seal[n]
        sources=load(folder/obs)
        past=load(folder/targets)
        roster=load(folder/"roster.json.gz")
        full=[r["id"] for r in (roster if name=="actions" else roster["rows"])]
        access=load(folder/"access.json")
        assert set(access)==set(full) and {s["id"] for s in sources}=={k for k,v in access.items() if v=="ok"}
        inputs[name]=dict(source_seal=digest(folder/"seal.json"),inputs={k:seal[k] for k in relevant},
                          roster=full,access=access)
        out[name]={s["id"]:one(s,past[s["id"]]) for s in sources}
    assert not set(inputs["actions"]["roster"])&set(inputs["registers"]["roster"])
    store(HERE/"source.json.gz",inputs,verify)
    store(HERE/"predictions.json.gz",out,verify)
    seal={n:digest(HERE/n) for n in ("PROTOCOL_RU.md","forecast.py","source.json.gz","predictions.json.gz")}
    store(HERE/"seal.json",seal,verify)
    print({k:(len(rows),sum(len(s["rows"]) for s in rows.values())) for k,rows in out.items()},seal)


if __name__=="__main__":
    main("--verify" in sys.argv)
