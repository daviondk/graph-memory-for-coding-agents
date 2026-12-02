"""Produce both possible tool-condition recommendations before inspecting any target node."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import chain
import sys
from roster import HERE,ROUND,read,save,select,sha
sys.path.insert(0,str(ROUND/"actions"))
from project import project
from model import apply,queues
from predict import inspect

KS=(1,2,3,5)
MODES=("full","k3","untyped","lru9","touch","search","k1","k2","k5")
TYPES=("read","edit")
FILES=("PROTOCOL_RU.md","roster.py","roster.json.gz","forecast.py","grade_reg.py","sources.json.gz","observed-actions.json.gz","access.json","forecasts.json.gz")


def front(first,older,k):
    result=[]
    for p in chain(first,older):
        if p not in result:
            result.append(p)
            if len(result)==k:break
    return tuple(result)


def update(old,x,action,k):
    t,r,s,c=old
    if x:s=front(x,s,k);c=min(k,len(x))
    if action:
        mode,p=action;t=front([p],t,k)
        if mode=="read":r=front([p],r,k)
    return t,r,s,c


def limited(mem,kind,untyped=False):
    t,r,s,c=mem;l=s[:c]
    reserve=front(t,chain(l,s),len(t)+len(s)+1)
    choices=(t,t,l) if untyped else (r,l,l) if kind=="read" else (t,t,t)
    out=[]
    for row in choices:
        for p in chain(row,reserve):
            if p not in out:out.append(p);break
    return out,sorted(set(chain(*choices,reserve)))


def project_all(src,labels,fits):
    nodes,chains,_,roots,invalid=inspect(src["nodes"])
    previous={};pred=[];empty=((),(),(),0)
    for i,parents in sorted(chains.items(),key=lambda z:(len(z[1]),z[0])):
        old_mem,old_lru=previous[nodes[i]["parent"]] if len(parents)>1 else ({k:empty for k in KS},())
        past=[(nodes[j]["fs"],*labels.get(str(j),[None,None])) for j in parents[:-1]]
        exact_pool=queues(past)
        distinct={tuple(x) for x,_,_ in past if x}
        raw=sum(len(x) for x in distinct)+sum(bool(a) for _,a,_ in past)
        pred_modes={}
        for typ in TYPES:
            predictions={};pools={}
            predictions["full"]=apply(exact_pool,fits[typ]["program"]);pools["full"]=sorted(set(exact_pool[1]))
            for k in KS:predictions["k"+str(k)],pools["k"+str(k)]=limited(old_mem[k],typ)
            predictions["untyped"],pools["untyped"]=limited(old_mem[3],typ,True)
            for tag,arr in (("lru9",old_lru),("touch",old_mem[3][0]),("search",old_mem[3][2])):
                predictions[tag]=list(arr[:3]);pools[tag]=sorted(set(arr))
            assert set(predictions)==set(MODES)
            pred_modes[typ]={"pred":predictions,"pools":pools}
        sizes={str(k):[len(x) for x in old_mem[k][:3]]+[old_mem[k][3]] for k in KS}
        pred.append(dict(node=i,parent=nodes[i]["parent"],by_type=pred_modes,sizes=sizes,raw=raw,lru=len(old_lru)))
        # Only after forecasting this node is its feedback used in its descendants.
        observed=labels.get(str(i));x=nodes[i]["fs"]
        next_mem={k:update(old_mem[k],x,observed,k) for k in KS}
        newer=front(x,old_lru,9) if x else old_lru
        if observed:newer=front([observed[1]],newer,9)
        previous[i]=next_mem,newer
    return {"forecasts":pred,"invalid":dict(invalid)}


def run(fetch,verify):
    roster=read(HERE/"roster.json.gz");assert select()==roster
    fits=read(ROUND/"actions/training.json")
    assert [fits[k]["program"] for k in ("read","edit","all")]==[[1,3,3],[0,0,0],[0,0,3]]
    if fetch:
        sources=[];all_labels={};status={}
        with ThreadPoolExecutor(max_workers=5) as pool:
            for row,(src,labels,st) in zip(roster["rows"],pool.map(project,roster["rows"])):
                q=row["id"];status[q]=st
                if st!="ok":continue
                for n in src["nodes"]:n.pop("forecast_target",None)
                sources.append(src);all_labels[q]=labels
        save(HERE/"sources.json.gz",sources,verify);save(HERE/"observed-actions.json.gz",all_labels,verify);save(HERE/"access.json",status,verify)
    sources=read(HERE/"sources.json.gz");all_labels=read(HERE/"observed-actions.json.gz")
    forecasts={src["id"]:project_all(src,all_labels[src["id"]],fits) for src in sources}
    save(HERE/"forecasts.json.gz",forecasts,verify)
    save(HERE/"seal.json",{f:sha((HERE/f).read_bytes()) for f in FILES},verify)
    print("available",len(sources),"targets generated for prefixes",sum(len(v["forecasts"]) for v in forecasts.values()))

if __name__=="__main__":run("--fetch" in sys.argv,"--verify" in sys.argv)
