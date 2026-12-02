"""Reproduce the exact group-withdrawal audit and its task-blocked microbenchmarks."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import gc
import gzip
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import platform
from random import Random
from statistics import mean, median
import sys
import time

import psutil

from operators import PLANS, conditional_solution, distances, layout, margins, scalar_keys

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
ROSTER = EXP/"graph_memory_round75/transfer/roster.json.gz"
SELECTION = EXP/"graph_memory_round79/cert/routing/audit.json.gz"
SEED = 803301


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def write(name,obj,verify):
    file = HERE/name
    raw = (json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        assert gzip.decompress(file.read_bytes())==raw if file.suffix==".gz" else file.read_bytes()==raw, name
    else:
        with file.open("xb") as handle:
            handle.write(gzip.compress(raw,mtime=0) if file.suffix==".gz" else raw)


def single_groups(events):
    n=len(events)
    return events,1<<(n-1),[1<<i for i in range(n-1)]


def panels():
    archive = read(SELECTION)["windows"]
    queries = {}
    meta = {}
    for w in read(ROSTER):
        uid = w["key"]
        if uid not in archive:
            continue
        key = "short-"+uid
        queries[key] = w["events"],w["fixed"],w["groups"]
        meta[key] = dict(panel="short",family=w["family"],task=archive[uid]["task_sha256"])
    assert len(queries)==80
    sys.path.insert(0,str(EXP/"graph_memory_round79/write/branches"))
    from check import trees, path_from_parent
    for (fam,uid), nodes in trees().items():
        candidates = []
        for key in nodes:
            path = path_from_parent(nodes,key)+[key]
            chain = [(len(nodes[k]["row"]),nodes[k]["row"]) for k in path if nodes[k]["row"]]
            candidates.append((-len(chain),key,chain))
        if not candidates:
            continue
        _,key,chain = min(candidates,key=lambda item:item[:2])
        if len(chain)>=2:
            rid = f"natural-{fam}-{uid}"
            queries[rid] = single_groups(chain)
            meta[rid] = dict(panel="natural",family=fam,task=uid,last=key)
    for size in (4,8,16,32,64,128):
        for run in range(8):
            rng = Random(SEED+size*100+run)
            ev=[]
            for _ in range(size+1):
                width=rng.randint(1,8)
                ev.append((width,rng.sample(range(32),width)))
            key=f"synthetic-{size}-{run}"
            queries[key]=single_groups(ev)
            meta[key]=dict(panel="synthetic",family=str(size),task=run)
    return queries,meta


def independent(case,mask):
    """Literal rational votes; later appearances break ties, including within a result."""
    events,fixed,groups=case
    active=fixed
    for i,group in enumerate(groups):
        if not mask & (1<<i):
            active |= group
    scores=defaultdict(Fraction)
    latest={}
    for i,(width,paths) in enumerate(events):
        if active & (1<<i):
            for j,path in enumerate(paths):
                scores[path]+=Fraction(1,width)
                latest[path]=(i,-j)
    return {p:(s,latest[p]) for p,s in scores.items()}


def independently_validate(case,answer):
    leader, witnesses=answer
    full=independent(case,0)
    assert leader == max(full,key=full.get)
    assert set(witnesses)==set(full)-{leader}
    memo={}
    for p,w in witnesses.items():
        if w is None:
            continue
        assert w>0 and w<1<<len(case[2])
        if w not in memo:
            memo[w]=independent(case,w)
        keys=memo[w]
        assert p in keys and (leader not in keys or keys[p]>keys[leader])


def audit_case(case,meta):
    events,_,groups=case
    assert all(len(set(paths))==len(paths) and width>=len(paths)>0 for width,paths in events)
    methods=list(PLANS) if len(groups)<=8 else list(PLANS)[:3]
    answers={name:PLANS[name](case) for name in methods}
    expected=distances(answers["Packed"])
    all_output={}
    for name,value in answers.items():
        assert value[0]==answers["Packed"][0] and distances(value)==expected
        independently_validate(case,value)
        all_output[name]=value[1]
    if len(groups)>8:
        # Keep the last eight optional groups, anchor every other group.
        extra=sum(groups[:-8])
        sub=events,case[1]|extra,groups[-8:]
        ref=PLANS["Worlds"](sub)
        assert all(distances(PLANS[name](sub))==distances(ref) for name in methods)
    _,rows=margins(case)
    flags=Counter()
    for path,components in rows.items():
        for policy in ("strict","favour"):
            w=conditional_solution(components,policy)
            d=None if w is None else w.bit_count()
            if d!=expected[path]:
                flags[policy]+=1
    finite=[v for v in expected.values() if v is not None]
    return dict(**meta,events=len(events),groups=len(groups),paths=len(expected)+1,
                leader=answers["Packed"][0],costs=expected,witnesses=all_output,tie_changes=flags,
                min_withdrawals=min(finite,default=None))


def generated_checks():
    rng=Random(SEED)
    for run in range(220):
        n=rng.randrange(2,9)
        events=[]
        for _ in range(n):
            width=rng.randint(1,5)
            events.append((width+rng.randrange(3),rng.sample(range(7),width)))
        ids=[rng.randrange(4) for _ in range(n-1)]+[-1]
        fixed=1<<(n-1)
        if run%3==0:
            fixed |= 1
        groups=[sum(1<<j for j,v in enumerate(ids) if v==k and not fixed & (1<<j)) for k in range(4)]
        case=events,fixed,[g for g in groups if g]
        ref=PLANS["Worlds"](case)
        for method in PLANS.values():
            out=method(case)
            assert out[0]==ref[0] and distances(out)==distances(ref)
            independently_validate(case,out)


def schedule(methods,rng):
    if len(methods)==3:
        orders=list(permutations(methods))
        rng.shuffle(orders)
        return orders
    orders=[]
    for _ in range(2):
        perm=list(methods)
        rng.shuffle(perm)
        shifts=list(range(4))
        rng.shuffle(shifts)
        orders.extend(perm[j:]+perm[:j] for j in shifts)
    return orders


def measure(cases,expected):
    rng=Random(SEED)
    proc=psutil.Process()
    allowed=proc.cpu_affinity()
    enabled=gc.isenabled()
    orders={k:schedule(tuple(expected[k]["witnesses"]),rng) for k in sorted(cases)}
    raw=defaultdict(lambda:defaultdict(list))
    try:
        proc.cpu_affinity([allowed[-1]])
        gc.disable()
        for uid,case in cases.items():
            for n in orders[uid][0]:
                PLANS[n](case)
        for step in range(8):
            uids=[k for k in sorted(cases) if len(orders[k])>step]
            rng.shuffle(uids)
            for k in uids:
                for n in orders[k][step]:
                    f=PLANS[n]
                    start=time.perf_counter_ns()
                    val=f(cases[k])
                    end=time.perf_counter_ns()
                    assert val[1]==expected[k]["witnesses"][n]
                    raw[k][n].append(end-start)
    finally:
        if enabled:
            gc.enable()
        proc.cpu_affinity(allowed)
    return dict(cpu=allowed[-1],os=platform.platform(),python=platform.python_version(),seed=SEED,ns=raw)


def pct(v,q):
    s=sorted(v)
    import math
    return s[max(0,math.ceil(q*len(s))-1)]


def summarize(ledger,times):
    panels=defaultdict(list)
    for k,item in sorted(ledger.items()):
        panel,fam=item["panel"],item["family"]
        panels[panel+"/"+fam].append(k)
        if panel=="natural" and item["events"]>=10:
            panels["natural-long/"+fam].append(k)
    output={}
    for name,ids in sorted(panels.items()):
        common=set.intersection(*(set(times["ns"][k]) for k in ids))
        methods={}
        for m in sorted(common):
            v=[median(times["ns"][k][m])/1000 for k in ids]
            methods[m]=dict(mean=mean(v),p50=median(v),p95=pct(v,.95))
        delta=[(median(times["ns"][k]["Packed"])-median(times["ns"][k]["Conditional"]))/1000 for k in ids]
        rng=Random(SEED)
        boot=[sum(rng.choices(delta,k=len(ids)))/len(ids) for _ in range(5000)]
        hist=Counter("unreachable" if ledger[k]["min_withdrawals"] is None else str(ledger[k]["min_withdrawals"]) for k in ids)
        output[name]=dict(n=len(ids),methods_us=methods,paired_us=dict(mean=mean(delta),ci=[pct(boot,.025),pct(boot,.975)],
                          faster=sum(x<0 for x in delta)),rivals=sum(ledger[k]["paths"]-1 for k in ids),
                          radius=dict(hist),groups_max=max(ledger[k]["groups"] for k in ids),
                          ties={p:sum(ledger[k]["tie_changes"].get(p,0) for k in ids) for p in ("strict","favour")})
    return output


def main(verify):
    generated_checks()
    cases,meta=panels()
    ledger={k:audit_case(case,meta[k]) for k,case in sorted(cases.items())}
    write("answers.json.gz",ledger,verify)
    if verify:
        timing=read(HERE/"times.json.gz")
    else:
        timing=measure(cases,ledger)
        write("times.json.gz",timing,False)
    for k,result in ledger.items():
        expected=8 if result["groups"]<=8 else 6
        assert set(result["witnesses"])==set(timing["ns"][k])
        assert all(len(x)==expected and min(x)>0 for x in timing["ns"][k].values())
    summary=summarize(ledger,timing)
    write("results.json",summary,verify)
    print("Cases",len(ledger),"primary",summary["short/moatless"])
    print("Verified 220 generated tests with rational witness checks.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
