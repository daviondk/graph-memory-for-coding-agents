"""Reconstruct choices from prior searches, independently of target revisions."""
from collections import Counter
import gzip
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import numpy as np


HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
BASE = EXP/"graph_memory_round85/agent"
RANKING = EXP/"graph_memory_round87/ranking"
sys.path.insert(0,str(BASE))
import source as blind
sys.path.insert(0,str(RANKING))
from model import encode, FLAT

spec = importlib.util.spec_from_file_location("r88_prior_mixture",EXP/"graph_memory_round86/adaptive_read/predict.py")
mixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mixture)
ARMS=("FileFlat","FileStatic","DefinitionFlat","DefinitionStatic","Direct")


def h(value):
    return sha256(value.encode() if isinstance(value,str) else value).hexdigest()


def read(path):
    body=path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)


def persist(path, value):
    body=(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode()
    if path.exists():
        assert read(path)==json.loads(body),path
    else:
        with path.open("xb") as file:
            file.write(gzip.compress(body,mtime=0) if path.suffix==".gz" else body)


def derive(groups, observed):
    rows=[row for row in groups if row]
    if not rows:
        return {"Flat":[],"Static":[]}
    confirmed=[observed] if groups[0] else []
    ids,X,_,_=encode(rows,confirmed)
    weights=read(RANKING/"results.json")["train"]["fits"]["Flat"]["weights"]
    w=np.array([weights[k] for k in FLAT])
    learned=[ids[i] for i in np.argsort(-(X[:,:len(FLAT)] @ w),kind="stable")]
    pool,probs=mixture.experts(rows,confirmed)
    _,scores=mixture.mixture(pool,probs,mixture.PRIOR)
    fixed=[f for f in sorted(pool,key=lambda f:-round(scores[f],15)) if f in ids]
    assert set(learned)==set(fixed)==set(ids)
    return dict(Flat=learned,Static=fixed)


def choices(evidence):
    anchor,second=evidence["anchor"],evidence["direct"]
    file_rank=derive(evidence["file_groups"],evidence["anchor_file"])
    symbol_rank=derive(evidence["definition_groups"],anchor)
    result={"Direct":dict(second=second,fallback=False)}
    for label,ranking in (("File",file_rank),("Definition",symbol_rank)):
        for policy,ordered in ranking.items():
            if label=="File":
                projected=(evidence["first_other_by_file"].get(f) for f in ordered)
            else:
                projected=iter(ordered)
            first=next((x for x in projected if x is not None and x!=anchor),None)
            result[label+policy]=dict(second=first or second,fallback=first is None)
    return result,dict(file=file_rank,definition=symbol_rank)


def parent_scene(task,previous):
    raw,files,defs,rank,order,menu,_=blind.scene(task)
    assert h((BASE/"trajectories.json.gz").read_bytes())==read(BASE/"seal.json")["files"]["trajectories.json.gz"]
    assert order[0]==previous["opening"] and {k:h(s) for k,s in raw.items()}==previous["source_sha"]
    terms=previous["terms"]
    groups=[blind.search(files,term) for term in terms]
    assert groups==previous["groups"]
    symbol_groups=[]
    for term in terms:
        frequencies={}
        for key,d in defs.items():
            amount=sum(files[d["path"]][i-1].casefold().count(term.casefold()) for i in d["lines"])
            if amount:
                frequencies[key]=amount
        symbol_groups.append(sorted(frequencies,key=lambda k:(-frequencies[k],k))[:8])
    by_file={}
    for key in order[1:]:
        by_file.setdefault(defs[key]["path"],key)
    return raw,files,defs,dict(anchor=order[0],anchor_file=defs[order[0]]["path"],direct=order[1],
              first_other_by_file=by_file,terms=terms,file_groups=groups,definition_groups=symbol_groups,
              planner_prompt=previous["planner"],source_sha=previous["source_sha"])


def slots_for(name,second,opening,windows):
    selected=[opening,second]
    if int(h(name+"|edit")[:8],16)%2:
        selected.reverse()
    return selected,{label:(key.split(":")[0],windows[key]) for label,key in zip("AB",selected)}
