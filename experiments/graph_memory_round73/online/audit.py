"""Branch-prefix replay with independent experts and counts of decisive strict ancestors."""
from collections import Counter
import gzip
import json
from pathlib import Path
import struct
import sys

HERE=Path(__file__).resolve().parent
OLD=HERE.parents[1]/"graph_memory_round72"
names=("typed","promoted","adaptive","global","prior")


def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def first(seq):
    return list(dict.fromkeys(seq))[:3]


def orders(events,kind):
    reads=[];touched=[];search=[];last=[];head=None;action_last=False
    for fs,label in events:
        if fs:
            search=first([*fs,*search]);last=fs[:3];head=fs[0];action_last=False
        if label:
            typ,p=label;touched=first([p,*touched]);head=p;action_last=True
            if typ=="read":reads=first([p,*reads])
    candidates=first(touched+last+search)
    seq=[]
    for group in ([reads,last,last] if kind=="read" else [touched]*3):
        value=next((x for x in group+candidates if x not in seq),None)
        if value is not None:seq.append(value)
    promoted=[head]+[x for x in seq if x!=head] if head in seq else seq[:]
    return seq,promoted,(2*action_last+int(kind=="edit"))


def replay(tree,labels,predicted,prior,actual_rows,stats,prior_fit):
    ns={n["id"]:n for n in tree["nodes"]}
    by={z["node"]:z for z in predicted}
    assert set(ns)==set(by)
    ancestors={}
    for i in ns:
        chain=[];j=ns[i]["parent"]
        while j is not None:
            assert j not in chain and j in ns
            chain.append(j);j=ns[j]["parent"]
        ancestors[i]=chain[::-1]
    cash={}
    for i in ns:
        past=[(ns[v]["fs"],labels.get(str(v))) for v in ancestors[i]]
        val=labels.get(str(i))
        if val:
            k,p=val; a,b,cell=orders(past,k)
            g=(a[:1]==[p])-(b[:1]==[p])
            if g:cash[i]=(cell,g)
    if prior_fit is not None:
        for cell,delta in cash.values():prior_fit[cell]+=delta
    for i in ns:
        prev=ancestors[i]
        past=[(ns[v]["fs"],labels.get(str(v))) for v in prev]
        gains=[cash[j] for j in prev if j in cash]
        d=[sum(z for cell,z in gains if cell==k) for k in range(4)]
        n=len(gains)
        cnt=[sum(cell==k for cell,_ in gains) for k in range(4)]
        published=by[i]
        assert published["N"]==n and published["D"]==d and published["prior_cell_writes"]==cnt
        packed=struct.pack("<iiiiI",*d,n)
        assert len(packed)==20 and struct.unpack("<iiiiI",packed)==(*d,n)
        stats["packed_state_checks"]+=1
        for kind in ("read","edit"):
            a,b,k=orders(past,kind)
            # Direct comparison of numerators for a local empirical estimate and the two pooled pseudo-votes.
            nt=sum(z==1 for _,z in gains);np=sum(z==-1 for _,z in gains)
            lt=sum(z==1 for j,z in gains if j==k);lp=sum(z==-1 for j,z in gains if j==k)
            use_t=(lt-lp)*(1+nt+np)+2*(nt-np-1)>0
            use_g=nt>np+1
            r=published["kinds"][kind]
            assert r==dict(typed=a,promoted=b,adaptive=a if use_t else b,global_typed=use_g,
                           adaptive_typed=use_t,prior_typed=prior[k],cell=k)
            stats["tool_condition_forecasts"]+=1
            actual=labels.get(str(i))
            if actual and actual[0]==kind:
                picks=[a,b,a if use_t else b,a if use_g else b,a if prior[k] else b]
                ptr=actual[1]
                row=actual_rows[tree["id"],i]
                assert row["ranks"]=={m:(o.index(ptr)+1 if ptr in o else 0) for m,o in zip(names,picks)}
                assert set(a)==set(b) and (i in cash)==(row["gain"]!=0)
                stats["scored_operations_checked"]+=1


def main(verify):
    frozen=read(HERE/"predictions.json.gz"); graded=read(HERE/"per-action.json.gz"); report=read(HERE/"results.json")
    files={"dev71":(OLD/"actions/observations.json.gz",OLD/"actions/closed-labels.json.gz"),
           "dev61":(OLD/"registers/sources.json.gz",OLD/"registers/observed-actions.json.gz"),"new":(HERE/"trees.json.gz",HERE/"feedback.json.gz")}
    prior=read(HERE/"prior.json")
    result={};differences=[0]*4
    for key,(a,b) in files.items():
        trees=read(a);labels=read(b)
        scored={(r["task"],r["node"]):r for r in graded[key]}
        bounds=Counter()
        for tree in trees:
            q=tree["id"]
            replay(tree,labels[q],frozen[key][q],prior["choose_typed"],scored,bounds,differences if key.startswith("dev") else None)
        assert len(scored)==bounds["scored_operations_checked"]
        for m in names:
            ranks=[r["ranks"][m] for r in scored.values()]
            agg=report["panels"][key]["metrics"][m]
            assert [sum(0<v<=k for v in ranks) for k in (1,2,3)]==[agg["hit1"],agg["hit2"],agg["hit3"]]
        result[key]=dict(bounds)
    assert differences==prior["difference_typed_minus_promoted"]
    # A high-branching fixture: changing a sibling label or the current label never alters the current forecast.
    from forecast_online import walk
    def node(i,j,fs):return dict(id=i,parent=j,fs=fs)
    tree=dict(nodes=[node(7,None,[1,7,9]),node(13,7,[]),node(19,13,[7,3,1]),node(25,19,[]),
                     node(26,25,[]),node(51,19,[]),node(52,51,[])])
    before={"13":["read",1],"25":["read",7],"51":["read",1],"52":["edit",7]}
    def decision(ys):return {r["node"]:r for r in walk(tree,ys,[False]*4)}
    try1=decision(before)
    other=dict(before);other.update({"25":["read",1],"26":["edit",9],"52":["read",9]})
    try2=decision(other)
    assert try1[52]==try2[52] and try1[26]["D"]!=try2[26]["D"]
    result["synthetic"]=dict(sibling_and_current_permuted=True,changed_ancestor_effect_visible=True)
    data=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"audit.json"
    if verify:assert file.read_bytes()==data
    else:file.write_bytes(data)
    print(result)


if __name__=="__main__":
    main("--verify" in sys.argv)
