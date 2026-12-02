"""Reversible event rows with selective or materialized reachability support."""
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"archive"))
from plans import (H, K, DeadlineIndex, closure, encode_list, entries, get_at,
                   parse_pairs, prepare as archive_prepare, query as archive_query, ready_read, uint)

PLANS=("raw","exceptions","all_promotions","answers_raw")


def wrap(extra,raw):
    return uint(len(extra))+extra+raw


def cut(blob):
    n,start=get_at(blob,0)
    return start,start+n


def source(blob,mode):
    return blob if mode=="raw" else blob[cut(blob)[1]:]


def prepare(streams,mode):
    if mode=="raw":
        return archive_prepare(streams,"raw")
    if mode=="answers_raw":
        states,encoded=archive_prepare(streams,"answers")
        values=[]
        for s,t,answers in encoded:
            den,paths=streams[s][t]
            values.append((s,t,wrap(answers,encode_list((den,*paths)))))
        return states,values
    states,values=[],[]
    for sid,seq in enumerate(streams):
        state=DeadlineIndex(H,K)
        previous={}
        for t,(den,paths) in enumerate(seq):
            state.add((den,paths))
            minimum=max(0,t-H+1)
            promotions={}
            for idx,p in enumerate(paths):
                deadline=state.deadlines.get(p,-1)
                if deadline>=minimum and deadline>previous.get(p,-1):
                    if mode=="all_promotions" or idx>=K:
                        promotions[p]=t-deadline
                    previous[p]=deadline
            states.append((sid,t))
            values.append((sid,t,wrap(entries(promotions),encode_list((den,*paths)))))
    return states,values


def head_ids(blob,offset):
    _,offset=get_at(blob,offset)
    for _ in range(K):
        if offset==len(blob):
            break
        path,offset=get_at(blob,offset)
        yield path


def query(db,mode,q):
    s,left,right,target=q
    if mode=="raw":
        return archive_query(db,"raw",q)
    if mode=="answers_raw":
        body=db.execute("SELECT b FROM body WHERE s=? AND t=?",(s,right)).fetchone()[0]
        start,stop=cut(body)
        result=ready_read(body[start:stop],right-left+1)
        return result if target is None else target in result
    rows=db.execute("SELECT t,b FROM body WHERE s=? AND t BETWEEN ? AND ? ORDER BY t",(s,left,right))
    result=set()
    for t,b in rows:
        start,stop=cut(b)
        if mode=="exceptions":
            if target is None:
                result.update(head_ids(b,stop))
            elif any(path==target for path in head_ids(b,stop)):
                return True
        # Decode directly from the prefix without materializing a raw-event copy.
        while start<stop:
            path,start=get_at(b,start)
            age,start=get_at(b,start)
            if t-age>=left:
                if target is None:
                    result.add(path)
                elif path==target:
                    return True
    return tuple(sorted(result)) if target is None else False
