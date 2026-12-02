"""Audit rank normalization without using the projection, shape, timeline or ranking implementations.

For N candidates, fixed protected prefix h and requested depths K, a candidate initially after
h + D (D = max(max(0,min(k,N)-h) for k in K)) cannot enter a requested prefix by ordinary
tail scanning: the stable insertion of up to two other candidates can only move it down.
It can appear when proposed. Keep the first D mobile identities and every distinct proposed
identity deeper than D, assigning the deeper identities increasing ordinals. For any choice
of input sublists and channels, first-occurrence deduplication commutes with the resulting
injective relabeling, including matches between channels. Thus the set of feasible sublists
and link counts coincide. The increasing labeling preserves the original-rank tie-break.
The fixed common protected prefix can be dropped from both sides of each equality.

The result assumes a fixed base version and ordering, stable completion of the tail, and
proposals drawn from valid unprotected ranks. It optimizes the number of retained references
within this sublist encoding for the requested ordered answers. It does not claim optimal
bytes, minimum streaming writes, or exact answers deeper than the largest requested depth.
A normalized shape shared across versions is a computational key; the decoded links remain
relative to the version that generated them.
"""
import argparse
import gzip
import hashlib
import itertools
import json
from collections import Counter
from functools import lru_cache
from pathlib import Path

HERE=Path(__file__).resolve().parent
UNSEEN=HERE.parent/"unseen"
PATHS=Path("D:/CodexResearch/x20-r67-unseen")


def read(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)


def render(base,keep,search,imports,depth):
    promoted=tuple(dict.fromkeys(search+imports))[:2]
    candidates=itertools.chain(itertools.islice(base,keep),promoted,
        (x for x in itertools.islice(base,keep,None) if x not in promoted))
    return tuple(itertools.islice(candidates,depth))


@lru_cache(maxsize=3)
def choices(n):
    return [k for k in range(1<<n)]


def sub(v,m):
    return tuple(x for j,x in enumerate(v) if m&(1<<j))


def feasible(base,h,s,a,depths,only_joint=False):
    # Return masks of source items, independent of the particular identifier encoding.
    configs=(3,) if only_joint else (0,1,2,3)
    @lru_cache(maxsize=None)
    def show(x,y):
        return tuple(render(base,h,x if m&1 else (),y if m&2 else (),k) for m in configs for k in depths)
    original=show(s,a)
    valid=tuple((u,v) for u in choices(len(s)) for v in choices(len(a)) if show(sub(s,u),sub(a,v))==original)
    show.cache_clear()
    return valid


def shape(n,h,s,a,depths):
    clipped=tuple(max(0,min(k,n)-h) for k in depths)
    d=max(clipped)
    deep=sorted({p-h for p in s+a if p-h>d})
    renumber={p:i+d+1 for i,p in enumerate(deep)}
    def norm(v):
        return tuple(renumber.get(p-h,p-h) for p in v)
    return d+len(deep),norm(s),norm(a),clipped


@lru_cache(maxsize=5000)
def shape_valid(n,s,a,depths,joint):
    return feasible(tuple(range(1,n+1)),0,s,a,depths,joint)


def pick(valid,s,a):
    # Tie-break on original numeric positions (not alphabetical file paths).
    return min(valid,key=lambda uv:(uv[0].bit_count()+uv[1].bit_count(),sub(s,uv[0]),sub(a,uv[1]),uv))


def exhaustive():
    checks=overlap=repeated=0
    for n in range(6):
        base=tuple(range(1,n+1))
        for h in range(n+1):
            suffix=base[h:]
            signals=[()]+[(p,) for p in suffix]+list(itertools.product(suffix,repeat=2))
            for s,a in itertools.product(signals,repeat=2):
                for ks in ((0,), (1,), (2,), (1,3,7)):
                    key=shape(n,h,s,a,ks)
                    for joint in (False,True):
                        permitted=feasible(base,h,s,a,ks,joint)
                        canonical=shape_valid(*key,joint)
                        assert canonical==permitted
                        assert pick(canonical,key[1],key[2])==pick(permitted,s,a)
                        checks+=1
                        overlap+=bool(set(s)&set(a))
                        repeated+=len(set(s))<len(s) or len(set(a))<len(a)
    return dict(cases=checks,both_channel_overlap=overlap,duplicate_within_a_channel=repeated,max_n=5)


def real():
    roster=read(UNSEEN/"cohort.json")["tasks"]
    states=read(UNSEEN/"states.json.gz")
    forecasts=read(UNSEEN/"forecasts.json.gz")
    catalogs={row["base"]:row["bytes_sha256"] for rep in read(UNSEEN/"catalogs.json.gz") for row in rep["catalogs"]}
    alias=read(HERE.parent/"demo/extra_paths.json.gz")
    official=read(HERE/"results.json.gz")
    paths={}
    rows={};windows=0;shared=0
    for channel,at in (("fresh",1),("stale",2)):
        for depths in ((3,),(1,3,5)):
            summary={x:Counter() for x in ("full","local","joint_only")}
            differing_steps=0;htrace=hashlib.sha256();steps=unique=0
            for trace,stream in sorted(forecasts.items()):
                issue=trace.split("/")[0];sha=roster[issue]["base"]
                if sha not in paths:
                    raw=(PATHS/(sha+".paths.gz")).read_bytes()
                    assert hashlib.sha256(raw).hexdigest()==catalogs[sha]
                    paths[sha]=json.loads(gzip.decompress(raw))
                tree=paths[sha];extras=alias.get(trace,{})
                def file(i):
                    return tree[i] if i<len(tree) else extras[str(i)]
                previous={};checked={};bases={}
                for step,record in sorted(stream.items(),key=lambda z:int(z[0])):
                    source=record[0]
                    ids,h,imports,_,_=states[trace][str(source)]
                    if source not in bases:
                        bases[source]=tuple(file(i) for i in ids)
                        assert len(bases[source])==len(set(bases[source]))
                    base=bases[source];n=len(base);s=tuple(record[at]);a=tuple(imports)
                    assert 0<=h<=n and all(h<p<=n for p in s+a)
                    key=source,s,a
                    if key not in checked:
                        sn=tuple(base[p-1] for p in s);an=tuple(base[p-1] for p in a)
                        keyshape=shape(n,h,s,a,depths)
                        modes={"full":(s,a)}
                        for m,joint in (("local",False),("joint_only",True)):
                            legal=feasible(base,h,sn,an,depths,joint)
                            canonical=shape_valid(*keyshape,joint)
                            assert legal==canonical
                            selected=pick(legal,s,a)
                            assert selected==pick(canonical,keyshape[1],keyshape[2])
                            modes[m]=(sub(s,selected[0]),sub(a,selected[1]))
                        gold=tuple(render(base,h,sn if mask&1 else (),an if mask&2 else (),k) for mask in range(4) for k in depths)
                        refs=modes["joint_only"]
                        ss=tuple(base[p-1] for p in refs[0]);aa=tuple(base[p-1] for p in refs[1])
                        joint=tuple(render(base,h,ss if mask&1 else (),aa if mask&2 else (),k) for mask in range(4) for k in depths)
                        checked[key]=modes,gold,gold!=joint
                        unique+=1
                    modes,gold,bad=checked[key]
                    if depths==(3,):
                        shared+=bool(set(s)&set(a))
                    for m,(x,y) in modes.items():
                        identity=(source,n,h,x,y)
                        if identity!=previous.get(m):
                            summary[m]["rows"]+=1
                            summary[m]["entries"]+=len(x)+len(y)
                        previous[m]=identity
                    htrace.update((json.dumps([trace,int(step),gold],separators=(",",":"))+"\n").encode())
                    differing_steps+=bad
                    steps+=1
                if depths==(3,) and channel=="fresh":
                    windows+=len(bases)
            title="R67-"+channel+"-"+"_".join(map(str,depths))
            ref=official[title]
            for m,totals in summary.items():
                assert (totals["rows"],totals["entries"])==(ref[m]["rows"],ref[m]["entries"])
            assert steps==ref["full"]["states"] and differing_steps==ref["joint_only"]["inexact_steps"]
            rows[title]=dict(steps=steps,distinct_states_checked=unique,ordered_name_answers=steps*4*len(depths),
                full_name_orders_sha256=htrace.hexdigest(),costs={m:dict(v) for m,v in summary.items()},joint_only_failing_steps=differing_steps)
    return dict(panels=rows,windows_with_forecasts=windows,trajectories_with_forecasts=sum(bool(v) for v in forecasts.values()),
        cross_channel_overlap_step_windows=shared,mapped_base_catalogs=len(paths))


def boundary():
    # The same ordered top three can hide a different fourth rank.
    names=("a","b","c","d","e")
    assert render(names,3,("e",),(),3)==render(names,3,(),(),3)
    assert render(names,3,("e",),(),4)!=render(names,3,(),(),4)
    return dict(base=list(names),keep=3,promoted=["e"],equal_at_3=True,
                full_fourth=render(names,3,("e",),(),4)[-1],without_link_fourth=render(names,3,(),(),4)[-1])

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    out=dict(small=exhaustive(),real=real(),depth_boundary=boundary())
    data=(json.dumps(out,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"independent.json"
    if args.verify:
        assert data==file.read_bytes()
    else:
        file.write_bytes(data)
    print(json.dumps(out))
