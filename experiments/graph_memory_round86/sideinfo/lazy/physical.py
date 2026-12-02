"""Lazy physical SQLite plans for the byte-identical winning reply dictionary."""

from collections import Counter
import importlib.util
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
spec=importlib.util.spec_from_file_location("r86_sideinfo",HERE.parent/"evaluate.py")
side=importlib.util.module_from_spec(spec)
spec.loader.exec_module(side)
from reply import image
from wire import parse
from routes import previous
from server import RAW

PLANS=("Full","Lazy","Probe","Length")


def decode_row(key, blob):
    width=8*len(blob)//52
    return int.from_bytes(key,"big"),previous.unraw(blob,width)


def arguments(values):
    return ",".join("?" for _ in values)


def key_bytes(values):
    return [k.to_bytes(8,"big") for k in values]


def filtered_join(predicate):
    k=predicate.keys
    if predicate.code==0 or (not k and predicate.code in (2,4)):
        return "1",[]
    if predicate.code==5:
        return "p.source BETWEEN ? AND ?",key_bytes(k)
    if not k:
        return "0",[]
    op="IN" if predicate.code in (1,3) else "NOT IN"
    return f"p.source {op} ({arguments(k)})",key_bytes(k)


class MeasuredDB:
    def __init__(self):
        self.archive=side.Archive()
        self.db=self.archive.db
        self.active=None
        self.explain={}
        self.db.set_trace_callback(self.trace)
        self.steps=0

    def trace(self,statement):
        if self.active and statement.lstrip().upper().startswith("SELECT"):
            self.active["sql"]+=1

    def tick(self):
        self.steps+=1
        return 0

    def query(self,sql,params,tag,m,vm):
        if tag not in self.explain:
            self.explain[tag]=[r[-1] for r in self.db.execute("EXPLAIN QUERY PLAN "+sql,params)]
        # Trace and VM accounting exclude EXPLAIN, writing, testing and frame encoding.
        old=m["sql"]
        self.active=m
        # A nonempty observer must be truthy even before the first SELECT.
        m["attempts"]+=1
        self.steps=0
        if vm:
            self.db.set_progress_handler(self.tick,1)
        try:
            rows=self.db.execute(sql,params).fetchall()
        finally:
            self.db.set_progress_handler(None,0)
            self.active=None
        assert m["sql"]==old+1
        m["calls_"+tag]+=1
        if vm:
            m["vm_steps"]+=self.steps
        return rows


def get_first(db,file,pred,m,vm):
    allowed,params=filtered_join(pred)
    sql=("SELECT p.source,a.body FROM posting AS p LEFT JOIN archive AS a "
         f"ON a.source=p.source AND ({allowed}) WHERE p.file=? ORDER BY p.source")
    keys_and_bodies=db.query(sql,[*params,file],"partition",m,vm)
    kept=[]
    excluded=[]
    for k,body in keys_and_bodies:
        m["source_key_bytes"]+=len(k)
        if body is None:
            key=int.from_bytes(k,"big")
            assert not pred.admits(key)
            excluded.append(key)
        else:
            key,row=decode_row(k,body)
            assert pred.admits(key)
            m["blob"]+=len(body)
            m["returned_blob"]+=len(body)
            kept.append((key,row))
    return kept,excluded


def fetch_anchors(db,excluded,m,vm):
    sql=f"SELECT source,body FROM archive WHERE source IN ({arguments(excluded)}) ORDER BY source"
    rows=db.query(sql,key_bytes(excluded),"anchors",m,vm)
    assert len(rows)==len(excluded)
    m["blob"]+=sum(len(body) for _,body in rows)
    m["anchor_blob"]+=sum(len(body) for _,body in rows)
    m["source_key_bytes"]+=sum(len(key) for key,_ in rows)
    return dict(decode_row(k,b) for k,b in rows)


def mode4_size(kept,file,intersect,count):
    """Bit length only. Widths depend on count, not the numerical values of references."""
    assert count>=len(intersect)
    seen=set(intersect)
    bits=0
    for _,row in kept:
        bits+=(len(row)-1).bit_length()
        for w in row:
            if w==file:
                continue
            bits+=1
            if w in seen:
                bits+=(count-1).bit_length()
            else:
                bits+=52
                count+=1
                seen.add(w)
    return 4 if not kept else 5+8*len(kept)+(bits+7)//8


def one(db,request,method,m,vm=False,force_four=False):
    file,pred=parse(request)
    anchors={}
    if method=="Full":
        rows=db.query(RAW,[file],"full",m,vm)
        kept=[]
        for key,b in rows:
            k,line=decode_row(key,b)
            m["blob"]+=len(b)
            m["source_key_bytes"]+=len(key)
            if pred.admits(k):
                kept.append((k,line))
                m["returned_blob"]+=len(b)
            else:
                anchors[k]=line
                m["anchor_blob"]+=len(b)
        candidates=[image(kept,file,anchors,i) for i in range(5)]
        best=min(range(5),key=lambda j:(len(candidates[j]),j))
        return candidates[best],candidates,anchors

    kept,excluded=get_first(db,file,pred,m,vm)
    external={w for _,line in kept for w in line if w!=file}
    choices=[image(kept,file,{},i) for i in range(4)]
    best=min(range(4),key=lambda j:(len(choices[j]),j))
    if not external or not excluded:
        if not kept:
            m["early_empty"]+=1
        elif not excluded:
            m["early_no_anchors"]+=1
        else:
            m["early_only_q"]+=1
        return (image(kept,file,{},4) if force_four else choices[best]),choices,{}
    wanted=len(choices[best])
    if not force_four and method in ("Probe","Length"):
        predicate=f"file IN ({arguments(external)}) AND source IN ({arguments(excluded)})"
        params=[*sorted(external),*key_bytes(excluded)]
        if method=="Probe":
            sql="SELECT 1 FROM posting WHERE "+predicate+" LIMIT 1"
            exists=db.query(sql,params,"probe",m,vm)
            m["other_integer_values"]+=len(exists)
            if not exists:
                m["early_disjoint"]+=1
                return choices[best],choices,{}
        else:
            sql="SELECT DISTINCT file FROM posting WHERE "+predicate
            matched={r[0] for r in db.query(sql,params,"intersection",m,vm)}
            m["other_integer_values"]+=len(matched)
            if not matched:
                m["early_disjoint"]+=1
                return choices[best],choices,{}
            if mode4_size(kept,file,matched,len(matched))>=wanted:
                m["early_lower_bound"]+=1
                return choices[best],choices,{}
            sql=f"SELECT COUNT(DISTINCT file) FROM posting WHERE source IN ({arguments(excluded)}) AND file<>?"
            [(size,)]=db.query(sql,[*key_bytes(excluded),file],"cardinality",m,vm)
            m["other_integer_values"]+=1
            expected_len=mode4_size(kept,file,matched,size)
            if expected_len>=wanted:
                m["early_exact_length"]+=1
                return choices[best],choices,{}
    anchors=fetch_anchors(db,excluded,m,vm)
    conditioned=image(kept,file,anchors,4)
    if not force_four and method=="Length":
        assert len(conditioned)==expected_len<wanted
    win=len(conditioned)<wanted
    m["materialized"]+=1
    m["strict"]+=int(win)
    return (conditioned if force_four or win else choices[best]),choices,anchors
