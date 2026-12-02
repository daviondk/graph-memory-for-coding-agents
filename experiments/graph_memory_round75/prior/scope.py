"""Determine which sources must be available to a visitor to reach position two."""
from collections import Counter, defaultdict
from functools import reduce
import gzip
from hashlib import sha256
import json
from math import lcm
from operator import or_
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
R73=HERE.parents[1]/"graph_memory_round73"
sys.path.insert(0,str(R73/"bitmap"))
from operators import bitmap
from panel import policies, prepare, reference, windows


def key(w,m):
    return (w["run"],m,w["session"],w["stop"])


def signature_sets(g):
    n=1<<g
    universe=(1<<n)-1
    return [((universe // (1+(1<<(1<<j)))) << (1<<j)) for j in range(g)]


def describe(es, fixed, groups):
    data=bitmap(es,fixed,groups)
    full=reference(prepare(es),(1<<len(es))-1)
    masks=defaultdict(int)
    for j,g in enumerate(groups):
        for i,(_,files) in enumerate(es):
            if (g>>i)&1:
                for p in files:masks[p]|=1<<j
    g=len(groups); columns=signature_sets(g)
    full_world=(1<<g)-1
    leaders=reduce(or_,[masks[p] for p in full[:2]],0)
    pinned_cache={}
    def available(W, free):
        if free not in pinned_cache:
            eligible=(1<<(1<<g))-1
            for j,col in enumerate(columns):
                if not free & (1<<j):eligible &= col
            pinned_cache[free]=eligible
        return bool(W & pinned_cache[free])
    out={}
    for p,W in data.items():
        local=masks[p]
        now=bool(W & (1<<full_world))
        assert now==(len(full)>1 and full[1]==p)
        row=(now,bool(W),available(W,local),available(W,local|leaders),bool(local))
        assert row[0]<=row[2]<=row[3]<=row[1]
        out[p]=row
    return out


def exhaustive(es, fixed, groups):
    # Independent enumerator: rank with integer fractions and explicit time/position
    # for every world, then inspect exactly which file IDs occur in removed groups.
    n=len(es)
    scale=lcm(*(d for d,_ in es))
    all_files={p for d,ls in es for p in ls}
    optional_files=[{p for i,(d,ls) in enumerate(es) if group & (1<<i) for p in ls} for group in groups]
    def rank(removed):
        active=(1<<n)-1
        for i,g in enumerate(groups):
            if removed & (1<<i):active ^= g
        assert (active & fixed)==fixed
        total=defaultdict(int);tag={}
        for i,(d,files) in enumerate(es):
            if not active & (1<<i):continue
            for pos,p in enumerate(files):
                total[p]+=scale//d;tag[p]=(i,-pos)
        return sorted(total,key=lambda p:(total[p],tag[p]),reverse=True)
    full=rank(0);leaders=set(full[:2]);runner=full[1] if len(full)>1 else None
    out={p:[p==runner,False,False,False,any(p in files for files in optional_files)] for p in all_files}
    for removed in range(1<<len(groups)):
        ordering=rank(removed)
        if len(ordering)<2:continue
        p=ordering[1];removed_sets=[q for i,q in enumerate(optional_files) if removed & (1<<i)]
        out[p][1]=True
        out[p][2]|=all(p in q for q in removed_sets)
        out[p][3]|=all(p in q or leaders & q for q in removed_sets)
    return {p:tuple(v) for p,v in out.items()}


def calc():
    units=[(w,*x) for w in windows() for x in policies(w)]
    cells=defaultdict(list)
    for w,m,f,groups in units:
        cells[(w["run"],m,len(groups)>=9)].append(key(w,m))
    audit_set={min(sub,key=lambda x:sha256(repr(x).encode()).hexdigest()) for sub in cells.values()}
    summaries=defaultdict(Counter)
    scopes=defaultdict(lambda:defaultdict(set))
    checked=[]
    receipts=[]
    exemplar=None
    for w,m,f,groups in units:
        k=key(w,m)
        out=describe(w["events"],f,groups)
        if k in audit_set:
            assert exhaustive(w["events"],f,groups)==out,k
            checked.append({"visit":k,"g":len(groups),"worlds":1<<len(groups),"files":len(out)})
        n=Counter(window_policy=1,worlds=1<<len(groups),files=len(out))
        for p,(current,reachable,own,strong,has_own) in sorted(out.items()):
            n["already_second"]+=current
            n["unreachable"]+=not reachable
            if current or not reachable:continue
            n["changeable"]+=1
            n["own_reaches"]+=own
            n["own_and_leaders_reaches"]+=strong
            n["own_misses"]+=not own
            n["strong_misses"]+=not strong
            n["own_misses_despite_optional_own_group"]+=not own and has_own
            n["own_misses_without_optional_own_group"]+=not own and not has_own
            if not strong and (exemplar is None or (len(groups),k,p)<exemplar[0]):
                exemplar=((len(groups),k,p),w,m,f,groups)
        receipts.append([*k,w["task"],len(groups),dict(n)])
        tags=["all",f"run{w['run']}/{m}","g>=9" if len(groups)>=9 else "g<=8"]
        for t in tags:
            summaries[t].update(n)
            for label in ("all","changeable","own_misses","strong_misses"):
                if label!="all" and not n[label]:continue
                entry=scopes[(t,label)]
                entry["policies"].add(k)
                entry["windows"].add((w["run"],w["session"],w["stop"]))
                entry["sessions"].add((w["run"],w["session"]))
                entry["tasks"].add(w["task"])
    sample=None
    if exemplar:
        (g,k,p),w,m,f,groups=exemplar
        es=w["events"];full=reference(prepare(es),(1<<len(es))-1)
        witness=min((z for z in range(1<<g) if 
            reference(prepare(es),f | sum(b for j,b in enumerate(groups) if not (z>>j)&1))[1:2]==[p]),
            key=lambda z:(z.bit_count(),z))
        sample=dict(visit=k,target=p,initial_rank=full.index(p)+1,free_groups=groups,required=f,
                    removed_group_indices=[j for j in range(g) if witness & (1<<j)],
                    active_source_mask=f | sum(b for j,b in enumerate(groups) if not (witness>>j)&1))
    return ({"counts":dict(summaries),
             "distinct":{t:{s:{c:len(sets) for c,sets in scopes[t,s].items()} for n,s in scopes if n==t} for t in summaries},
             "audit":sorted(checked,key=lambda v:v["visit"]),"example":sample},receipts)


def main():
    results,raw=calc()
    files={"results.json":(json.dumps(results,sort_keys=True,indent=2)+"\n").encode(),
           "per-window.json.gz":gzip.compress((json.dumps(raw,sort_keys=True,separators=(",",":"))+"\n").encode(),mtime=0)}
    for name,data in files.items():
        path=HERE/name
        if "--verify" in sys.argv:assert path.read_bytes()==data
        else:path.write_bytes(data)
    print(results["counts"]["all"],results["distinct"]["all"],results["example"])


if __name__=="__main__":main()
