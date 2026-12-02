"""Independent replay of task selection, 375 fits and exact action-conditioned forecasts from rooted trees."""
from collections import Counter, defaultdict
from copy import deepcopy
from fractions import Fraction
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
NATIVE=HERE.parent/"native"
NAMES=("touch","reads","edits","last_search","vote")
TYPES=("all","read","edit")
RELEASES=("lite/20241117_moatless_claude-3.5-sonnet-20241022","verified/20250611_moatless_claude-4-sonnet-20250514")
PROJECTS=("astropy/astropy","matplotlib/matplotlib","scikit-learn/scikit-learn","sphinx-doc/sphinx","sympy/sympy")
KNOWN={"astropy__astropy-12907","django__django-11039","scikit-learn__scikit-learn-13439","scikit-learn__scikit-learn-13779"}


def read(path):
    body=path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)


def verify_roster():
    ledger=read(NATIVE/"source-ledger.json.gz")
    previous={v["id"] for n in ("cohort.json","alt-cohort.json") for v in read(NATIVE/n)["roster"]}
    blocked=KNOWN|previous
    selected=[]
    for release in RELEASES:
        for repo in PROJECTS:
            pool=[r for r in ledger if r.get("repo")==repo and r["release"]==release and
                  r["status"]=="eligible" and r["id"] not in blocked]
            keys={r["key"]:sha256(("R72-arg|"+r["key"]).encode()).hexdigest() for r in pool}
            head=sorted(pool,key=lambda r:keys[r["key"]])[:10]
            selected.extend(head)
            blocked.update(r["id"] for r in head)
    assert selected==read(HERE/"roster.json.gz")
    new={r["id"] for r in selected}
    assert len(selected)==len(new)==71 and not new&(KNOWN|previous)
    return dict(test_ids=len(new),prior_cohort_unique=len(previous),prior_known=len(KNOWN),
                overlapping_ids=0,by_release=dict(Counter(r["release"] for r in selected)))


def ordered(seq):
    # Return first occurrences in the order supplied.
    seen=set()
    out=[]
    for x in seq:
        if x not in seen:
            out.append(x)
            seen.add(x)
    return out


def memory(earlier):
    touches=[(typ,path) for _,label in earlier if label for typ,path in [label]]
    kinds=[]
    for k in (None,"read","edit"):
        kinds.append(ordered(p for typ,p in touches[::-1] if k is None or k==typ))
    sets=ordered(tuple(fs) for fs,_ in earlier if fs)
    scores={}
    for fs in sets:
        assert len(fs)==len(set(fs))
        for pos,f in enumerate(fs):
            previous_vote,best=scores.get(f,(0,pos))
            scores[f]=(previous_vote+Fraction(1,len(fs)),min(best,pos))
    vote=sorted(scores,key=lambda f:(-scores[f][0],scores[f][1],f))
    qs=kinds+[list(sets[-1]) if sets else [],vote]
    return qs,ordered(qs[0]+qs[3]+qs[4])


def run_program(state, instructions):
    qs,union=state
    out=[]
    for k in instructions:
        available=next((f for f in (*qs[k],*union) if f not in out),None)
        if available is not None:
            out.append(available)
    return out


def traverse(record, feedback):
    # Propagate immutable parent state to children. There is no lookup of a current/other-branch label to predict a node.
    nodes={n["id"]:n for n in record["nodes"]}
    assert len(nodes)==len(record["nodes"])
    by_parent=defaultdict(list)
    for i,n in nodes.items():
        by_parent[n["parent"]].append(i)
    reached=set()
    def descend(i,chain,earlier):
        assert i not in reached
        reached.add(i)
        if chain:
            yield i,(list(chain),memory(earlier))
        # Commit new evidence only after the current forecast.
        past=(*earlier,(nodes[i]["fs"],feedback.get(str(i))))
        for child in by_parent[i]:
            yield from descend(child,(*chain,i),past)
    if len(by_parent[None])==1:
        yield from descend(by_parent[None][0],(),())


def fit():
    data=read(NATIVE/"projection.json.gz")
    label=read(NATIVE/"closed-labels.json.gz")
    current=read(HERE/"training.json")
    assert len(data)==len({r["id"] for r in data})==39
    assert {r["release"] for r in data}==set(RELEASES)
    rows=[]
    for rec in data:
        mapping=label[rec["id"]]
        for i,(_,state) in traverse(rec,mapping):
            if str(i) in mapping:
                k,p=mapping[str(i)]
                rows.append((k,p,state))
    programs=list(product(range(5),repeat=3))
    fits={}
    for cond in TYPES:
        sample=[(p,context) for typ,p,context in rows if cond in ("all",typ)]
        def criterion(prog):
            ranks=[next((i for i,f in enumerate(run_program(c,prog),1) if f==p),4) for p,c in sample]
            return (sum(v<=3 for v in ranks),ranks.count(1),sum(v<=2 for v in ranks),
                    -int(prog[0]!=prog[1])-int(prog[1]!=prog[2]))
        scores=[criterion(prog) for prog in programs]
        optimum=max(scores)
        best=min(p for p,obj in zip(programs,scores) if obj==optimum)
        fits[cond]=list(best)
        assert current[cond]==dict(program=list(best),instructions=[NAMES[j] for j in best],n=len(sample),fit=list(optimum))
    return fits,dict(tasks=len(data),training_actions=len(rows),read=sum(k=="read" for k,_,_ in rows),
                     edit=sum(k=="edit" for k,_,_ in rows),candidate_programs=len(programs),objectives_fitted=3,
                     programs_tested=3*len(programs))


def methods(fits):
    return {**fits,**{n:[i]*3 for i,n in enumerate(NAMES)},"mixed":[0,3,0]}


def synthetic(fits):
    # Explicitly test the production forecaster, using this auditor's replay as the reference.
    sys.path.insert(0,str(HERE))
    from model import forecast_one
    f={k:{"program":v} for k,v in fits.items()}
    node=lambda i,parent,fs:dict(id=i,parent=parent,fs=fs,forecast_target=False)
    templates=[
      ([node(10,None,[10,20]),node(12,10,[31]),node(50,12,[85]),
        node(11,10,[40,41]),node(51,11,[61])],{"10":["read",90],"12":["edit",92],"11":["read",91],"50":["read",51]},50,12,11),
      ([node(2,None,[2,3]),node(5,2,[7,9]),node(9,5,[7,9]),node(25,9,[11]),node(4,5,[4]),
        node(6,4,[6])],{"2":["edit",21],"5":["read",25],"9":["read",29],"4":["edit",24],"25":["edit",35]},25,9,4)]
    checks=Counter()
    for ns,labels,target,ancestor,sibling in templates:
        def choices(nodes,gold):
            rec=dict(nodes=nodes)
            out={r["node"]:r for r in forecast_one(rec,gold,f)}
            independent=dict(traverse(rec,gold))
            assert set(out)==set(independent)
            for i,(prefix,st) in independent.items():
                assert out[i]["prefix"]==prefix and out[i]["candidates"]==st[1]
                assert out[i]["predictions"]=={k:run_program(st,p) for k,p in methods(fits).items()}
            return out[target]
        base=choices(ns,labels)
        for pos in (target,sibling):
            perturbed=deepcopy(ns)
            for n in perturbed:
                if n["id"]==pos:
                    n["fs"]=[8701,8702]; n["forecast_target"]=True
            y=dict(labels)
            y[str(pos)]=["read" if labels[str(pos)][0]=="edit" else "edit",8801]
            assert choices(perturbed,y)==base
            checks["current_or_sibling_perturbations"]+=1
        # Put both original current & sibling labels through an explicit permutation.
        y=dict(labels); y[str(sibling)],y[str(target)]=y[str(target)],y[str(sibling)]
        assert choices(ns,y)==base
        checks["current_sibling_label_swaps"]+=1
        y=dict(labels); y[str(ancestor)]=["edit",9999]
        assert choices(ns,y)["candidates"]!=base["candidates"]
        checks["strict_ancestor_positive_controls"]+=1
        assert choices(list(reversed(ns)),labels)==base
        checks["permuted_node_orders"]+=1
    return dict(checks)


def compare_frozen(fits):
    seal=read(HERE/"seal.json")
    assert all(sha256((HERE/k).read_bytes()).hexdigest()==v for k,v in seal.items())
    data=read(HERE/"observations.json.gz")
    labels=read(HERE/"closed-labels.json.gz")
    fr=read(HERE/"predictions.json.gz")
    expected={v["id"]:v for v in read(HERE/"roster.json.gz")}
    access=read(HERE/"access.json")
    assert set(access)==set(expected)
    assert {r["id"] for r in data}==set(fr)==set(labels)=={k for k,s in access.items() if s=="ok"}
    programs=methods(fits)
    counts=Counter()
    scored=[]
    for r in data:
        key=r["id"]
        assert expected[key]["repo"]==r["repo"] and expected[key]["release"]==r["release"]
        raw={n["id"]:n for n in r["nodes"]}
        L=labels[key]
        checked=set()
        byid={p["node"]:p for p in fr[key]}
        assert len(byid)==len(fr[key])
        counts["tasks"]+=1
        children=Counter(n["parent"] for n in raw.values() if n["parent"] is not None)
        counts["branchpoints"]+=sum(v>1 for v in children.values())
        counts["root_labels"]+=sum(n["parent"] is None and str(j) in L for j,n in raw.items())
        reached=set()
        for i,(anc,mem) in traverse(r,L):
            reached.add(i)
            checked.add(i)
            p=byid[i]
            assert p["parent"]==raw[i]["parent"]==anc[-1] and p["prefix"]==anc and i not in anc
            parents=anc[1:]+[i]
            assert all(raw[b]["parent"]==a for a,b in zip(anc,parents))
            assert p["candidates"]==mem[1] and set(p["predictions"])==set(programs)
            P={k:run_program(mem,v) for k,v in programs.items()}
            assert P==p["predictions"]
            counts["node_forecasts"]+=1
            counts["model_order_checks"]+=len(P)
            if str(i) not in L:
                continue
            typ,path=L[str(i)]
            order=dict(P)
            order["typed"]=P[typ]
            order["swapped"]=P["read" if typ=="edit" else "edit"]
            ranks={k:(seq.index(path)+1 if path in seq else 0) for k,seq in order.items()}
            scored.append(dict(task=key,node=i,release=r["release"],repo=r["repo"],kind=typ,ranks=ranks,
                               covered=path in mem[1],changed=order["typed"]!=order["all"]))
            counts["scored_operations"]+=1
            counts["candidate_covered"]+=path in mem[1]
            counts["empty_pool_scored"]+=not mem[1]
            counts["declared_target_flags_agreed"]+=bool(raw[i]["forecast_target"])
        assert checked==set(byid)
        counts["unrooted_labels"]+=len(set(map(int,L)) - reached - {j for j,n in raw.items() if n["parent"] is None})
    return counts,scored


def compare_grade(rows):
    details=read(HERE/"per-action.json.gz")
    key=lambda r:(r["task"],r["node"])
    assert sorted(rows,key=key)==sorted(details,key=key)
    forecast=read(HERE/"results.json")
    assert forecast["total_nodes_predicted"]==1596 and forecast["selected"]==71
    result={}
    def tally(rlist,frozen,name):
        assert frozen["n"]==len(rlist) and frozen["coverage"]==sum(r["covered"] for r in rlist)
        assert frozen["changed"]==sum(r["changed"] for r in rlist)
        assert frozen["tasks"]==len({r["task"] for r in rlist})
        counts={}
        for m in rlist[0]["ranks"]:
            ranks=[r["ranks"][m] for r in rlist]
            h=[sum(1 for v in ranks if 1<=v<=k) for k in (1,2,3)]
            reference=frozen["metrics"][m]
            assert h==[reference["hit"+str(k)] for k in (1,2,3)]
            mrr=sum((Fraction(1,v) for v in ranks if v),Fraction(0))/len(ranks)
            assert abs(float(mrr)-reference["mrr3"])<1e-12
            counts[m]=h
        win=loss=0
        for r in rlist:
            a,b=(r["ranks"][m] in (1,2,3) for m in ("typed","all"))
            win+=a and not b
            loss+=b and not a
        assert (win,loss,len(rlist)-win-loss)==tuple(frozen["primary"][m] for m in ("wins","losses","ties"))
        result[name]=dict(n=len(rlist),tasks=frozen["tasks"],hit_counts=counts,wins=win,losses=loss)
    tally(rows,forecast["all"],"all")
    for k in ("kind","release","repo"):
        for value in sorted({r[k] for r in rows}):
            tally([r for r in rows if r[k]==value],forecast["by_"+k][value],k+"/"+value)
    return result


def main(verify):
    roster=verify_roster()
    fits,train=fit()
    synth=synthetic(fits)
    if "--development-only" in sys.argv:
        print(roster,train,synth)
        return
    counts,rows=compare_frozen(fits)
    output=dict(roster=roster,training=train,programs=fits,synthetic=synth,projection=dict(counts),
                hits=compare_grade(rows))
    payload=(json.dumps(output,indent=2,sort_keys=True)+"\n").encode()
    file=HERE/"audit.json"
    if verify:
        assert file.read_bytes()==payload
    else:
        file.write_bytes(payload)
    print(dict(counts), output["hits"])


if __name__=="__main__":
    main("--verify" in sys.argv)
