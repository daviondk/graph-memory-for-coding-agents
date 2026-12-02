from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import md5
import sys
import time
from urllib.parse import quote
from choose import HERE,ROUND,read,save,select,sha
from policy import EMPTY,issue,transition
from cohort import get,S3
from alt_extract import log_projection
from alt_predict import agreement
from predict import inspect
sys.path.insert(0,str(ROUND/"actions"))
from model import apply,queues

def obtain(obj):
    for attempt in range(3):
        try:
            blob,head=get(S3+quote(obj["key"]),obj["bytes"],{"If-Match":'"'+obj["etag"]+'"'})
            assert len(blob)==obj["bytes"] and md5(blob).hexdigest()==obj["etag"]
            assert (head.get("ETag",head.get("etag")) or "").strip('"')==obj["etag"]
            sections,stats=log_projection(blob)
            # Rank-preserving aliases, used only for equality and tie order. Absolute names stay local.
            names={p for s in sections for n in s["nodes"] for p in n["fs"]}
            names.update(n["y"][1] for s in sections for n in s["nodes"] if n["y"])
            alias={p:i for i,p in enumerate(sorted(names,key=lambda p:sha(("R71-tree|"+p).encode())),1)}
            labels=[]
            for j,s in enumerate(sections):
                for n in s["nodes"]:
                    n["fs"]=[alias[p] for p in n["fs"]];y=n.pop("y")
                    if y:labels.append([j,n["id"],y[0],alias[y[1]]])
            return dict(id=obj["id"],repo=obj["repo"],sections=sections,stats=stats,sha=sha(blob)),labels,"ok"
        except (OSError,ValueError,TypeError) as err:
            if attempt==2:return None,None,type(err).__name__+": "+str(err)[:110]
            time.sleep(.5*(attempt+1))

def forecast(hist):
    mem=EMPTY;lru=[]
    for search,kind,p in hist:
        act=(kind,p) if kind else None;mem=transition(mem,search,act)
        if search:lru=list(dict.fromkeys([*search,*lru]))[:9]
        if act:lru=list(dict.fromkeys([p,*lru]))[:9]
    full=queues(hist);modes={}
    for t,prog in (("read",[1,3,3]),("edit",[0,0,0])):
        old,new,leader=issue(mem,t);assert leader==next(iter(lru),None) and set(old)==set(new)
        modes[t]=dict(typed=old,promoted=new,full=apply(full,prog),lru=lru[:3])
    return dict(modes=modes,leader=leader,refs=sum(len(x) for x in mem[:3]),c=mem[3],source_bit=mem[4])

def build_code(sources,labels):
    preds={}
    for src in sources:
        q=src["id"];rows=[];ys={(j,i):(k,p) for j,i,k,p in labels[q]}
        certified,_,_=agreement(src["sections"])
        for j,s in enumerate(src["sections"]):
            if not s["align"]:continue
            ns={n["id"]:n for n in s["nodes"]};hist=[]
            for pos,i in enumerate(s["first"]):
                n=ns[i];assert n["fully_observed"]
                if pos:
                    assert n["parent"]==s["first"][pos-1]
                    rec=forecast(hist);rec.update(section=j,node=i,chain=certified.get((j,i)))
                    rows.append(rec)
                y=ys.get((j,i),(None,None));hist.append((n["fs"],*y))
        preds[q]=rows
    return preds

def build_moat(sources,labels):
    preds={}
    for src in sources:
        q=src["id"];ns,chains,_,_,inv=inspect(src["nodes"]);assert not inv
        rows=[]
        for i,path in chains.items():
            hist=[(ns[j]["fs"],*labels[q].get(str(j),[None,None])) for j in path[:-1]]
            rec=forecast(hist);rec.update(node=i,section=0,chain=None);rows.append(rec)
        preds[q]=rows
    return preds

def main(fetch,verify):
    roster=read(HERE/"roster.json.gz");assert select()==roster
    if fetch:
        src=[];ys={};status={}
        with ThreadPoolExecutor(max_workers=5) as pool:
            for obj,(s,y,ok) in zip(roster["rows"],pool.map(obtain,roster["rows"])):
                q=obj["id"];status[q]=ok
                if s:src.append(s);ys[q]=y
        save(HERE/"sources.json.gz",src,verify);save(HERE/"actions.json.gz",ys,verify);save(HERE/"access.json",status,verify)
    preds={"codestory":build_code(read(HERE/"sources.json.gz"),read(HERE/"actions.json.gz")),
           "moat71":build_moat(read(ROUND/"actions/observations.json.gz"),read(ROUND/"actions/closed-labels.json.gz")),
           "moat61":build_moat(read(ROUND/"registers/sources.json.gz"),read(ROUND/"registers/observed-actions.json.gz"))}
    save(HERE/"predictions.json.gz",preds,verify)
    files=["PROTOCOL_RU.md","roster.json.gz","choose.py","policy.py","project_lead.py","grade_lead.py","actions.json.gz","sources.json.gz","access.json","predictions.json.gz"]
    save(HERE/"seal.json",{p:sha((HERE/p).read_bytes()) for p in files},verify)
    print({k:(len(v),sum(map(len,v.values()))) for k,v in preds.items()})

if __name__=="__main__":main("--fetch" in sys.argv,"--verify" in sys.argv)
