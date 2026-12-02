"""Online ingest, exact anchor minimality and lossless rank replay."""
from collections import Counter
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
sys.path.insert(0,str(HERE.parent/"slots"))
from io72 import save
from evaluate import windows, reference, prepare as raw_prepare, legal
from cohorts import compile_memory,inventory
from engine import StreamMemory, prepare,recommend


def inspect(memory,es,allowed,exhaustive):
    data=memory.snapshot()
    weights=prepare(data)
    packed=raw_prepare(es)
    members={}
    for j,(_,ids) in enumerate(es):
        for p in ids:
            members[p]=members.get(p,0)|(1<<j)
    warm=set(data["masks"])
    assert data["masks"]=={p:members[p] for p in warm}
    anchors={(j,p) for j,ps in enumerate(data["anchors"]) for p in ps}
    found=set()
    for j,(_,ids) in enumerate(es):
        prefix=(1<<(j+1))-1
        cache={}
        for p in ids:
            mask=members[p]&prefix
            if mask not in cache:
                cache[mask]=set(reference(packed,mask)[:memory.k])
            if p in cache[mask]:
                found.add((j,p))
    assert found==anchors
    actual_pairs=set()
    rows_seen=0
    for mask in allowed:
        expected=reference(packed,mask)[:memory.k]
        actual=recommend(data,weights,mask)
        assert expected==actual
        rows_seen+=1
        if exhaustive:
            for p in expected:
                actual_pairs.add(((members[p]&mask).bit_length()-1,p))
    if exhaustive:
        assert actual_pairs==anchors
    raw_n=sum(d for d,_ in es)
    counts=dict(windows=1,worlds=rows_seen,source_occurrences=raw_n,
                raw_ids=len(members),hot_ids=len(warm),anchor_cells=len(anchors),
                ideal_all_occurrences=sum(members[p].bit_count() for p in warm),
                class_cells=inventory(compile_memory(es,memory.k))["kept_occurrences"],
                stored_window_deadlines=sum(len(v) for _,_,v in memory.rows),
                write_expiry_ids=raw_n,write_masks=len(memory.members))
    return counts


def run():
    totals={}
    logs=[]
    last_key=None
    for w in windows():
        key=w["run"],w["session"]
        if key!=last_key:
            states={h:StreamMemory(h,3) for h in (1,8,16)}
        last_key=key
        es=w["events"]
        res={}
        for h,mem in states.items():
            previous=mem.work.copy()
            mem.append(es[-1][1])
            assert len(mem.rows)==min(w["stop"],h)
            sub=es[-h:]
            full=(1<<len(sub))-1
            allow=range(full+1) if h<=8 else legal([1<<j for j in range(len(sub))],w["blocks"][-1])
            nn=inspect(mem,sub,allow,h<=8)
            # Every grouped mask is a subset of the matched independent masks just checked.
            if h==16 and w["run"] in ("3","4"):
                nn["matched_grouped_worlds"]=1<<(len(w["blocks"])-1)
            nn.update(mem.work-previous)
            label=f"{w['run']}/H{h}"
            totals.setdefault(label,Counter()).update(nn)
            res[str(h)]=nn
        logs.append(dict(run=w["run"],session=w["session"],task=w["task"],stop=w["stop"],counts=res))
    return totals,logs


if __name__=="__main__":
    verify="--verify" in sys.argv
    out,rows=run()
    save(HERE/"results.json",out,verify)
    save(HERE/"per-window.json.gz",rows,verify)
    for k,n in out.items():
        if k.endswith("/H16"):
            print(k,n)
