"""Fetch only frozen objects and issue all modes under both possible tool kinds before grading."""
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import sys
from roster import HERE,R73,OLD,read,sha,store,select
sys.path.insert(0,str(R73/"robust_read"))
import predict_reads as native
sys.path.insert(0,str(OLD/"leader"))
import project_lead
sys.path.insert(0,str(OLD/"actions"))
from project import project
from alt_predict import agreement

MODES=("world","decay","borda","mean_vote","full_vote","promoted","typed","lru")

@lru_cache(maxsize=16384)
def additions(history):
    if not history:return [],[],(0,0,0,0,0)
    prepared=native.prepare([(len(row),row) for row in history])
    h=len(history);all_on=(1<<h)-1;last=1<<(h-1)
    original=native.reference(prepared,all_on)
    age=Counter();pos=Counter()
    for bit,weight,ids in prepared:
        for index,file in enumerate(ids):
            # bit i is 2**i, equal to a common factor times 2**(-age).
            age[file]+=weight*bit
            if index<3:pos[file]+=3-index
    decay=sorted(original,key=lambda p:age[p],reverse=True)[:3]
    borda=sorted(original,key=lambda p:pos[p],reverse=True)[:3]
    world_mass=Counter();world_additions=0
    for extra in range(last):
        top=native.reference(prepared,last|extra)[:3]
        world_additions+=len(top)
        for key in top:world_mass[key]+=6//len(top)
    expect=sorted(original,key=lambda p:world_mass[p],reverse=True)[:3]
    assert expect==native.aggregate(history)[0]["world"]
    visits=last*len(history[-1])+(last//2)*sum(len(s) for s in history[:-1])
    return decay,borda,(last,world_additions,visits,sum(map(len,history)),sum(min(3,len(row)) for row in history))

def collect(selection):
    all_sources={};labels={};access={}
    for name,pool in selection["rows"].items():
        sources=[];out={};log={}
        fn=project if name=="moatless" else project_lead.obtain
        with ThreadPoolExecutor(max_workers=4) as thread:
            for task,(src,feedback,status) in zip(pool,thread.map(fn,pool)):
                q=task["id"];log[q]=status
                if src:
                    if name=="moatless":
                        for n in src["nodes"]:n.pop("forecast_target",None)
                    sources.append(src);out[q]=feedback
        all_sources[name]=sources;labels[name]=out;access[name]=log
    return all_sources,labels,access

def recommend(state):
    result=native.emit(state)
    d,b,work=additions(state[0])
    for by in result["orders"].values():by.update(decay=d,borda=b)
    return dict(**result,cost=list(work))

def project_sources(sources,labels):
    forecasts={name:[] for name in sources}
    for panel,entries in sources.items():
        dest=forecasts[panel]
        for src in entries:
            q=src["id"];ys=labels[panel][q]
            histories={}
            def one(state,j,i,chain):
                hist=state[0]
                if hist not in histories:histories[hist]=len(histories)
                dest.append(dict(id=q,section=j,node=i,chain=chain,history=histories[hist],**recommend(state)))
            if panel=="moatless":
                children=defaultdict(list)
                for n in src["nodes"]:children[n["parent"]].append(n)
                def dfs(parent,state):
                    for n in children[parent]:
                        i=n["id"];one(state,0,i,None)
                        dfs(i,native.advance(state,n["fs"],ys.get(str(i))))
                dfs(None,native.START)
            else:
                aligned,_,_=agreement(src["sections"])
                actions={(j,i):(k,p) for j,i,k,p in ys}
                for j,section in enumerate(src["sections"]):
                    if not section["align"]:continue
                    ns={n["id"]:n for n in section["nodes"]};state=native.START
                    for idx,i in enumerate(section["first"]):
                        n=ns[i];assert n["fully_observed"]
                        if idx:
                            assert n["parent"]==section["first"][idx-1]
                            one(state,j,i,aligned.get((j,i)))
                        state=native.advance(state,n["fs"],actions.get((j,i)))
    return forecasts

def run(fetch,verify):
    roster=read(HERE/"roster.json.gz");assert select()==roster
    if fetch:
        sources,labels,access=collect(roster)
        store(HERE/"sources.json.gz",sources,verify);store(HERE/"actions.json.gz",labels,verify);store(HERE/"access.json",access,verify)
    sources=read(HERE/"sources.json.gz");labels=read(HERE/"actions.json.gz")
    preds=project_sources(sources,labels);store(HERE/"predictions.json.gz",preds,verify)
    files=("PROTOCOL_RU.md","roster.json.gz","roster.py","forecast.py","score.py","sources.json.gz","actions.json.gz","access.json","predictions.json.gz")
    store(HERE/"prediction-seal.json",{f:sha(HERE/f) for f in files},verify)
    print("available",{p:len(s) for p,s in sources.items()},"prediction prefixes",{p:len(s) for p,s in preds.items()})

if __name__=="__main__":run("--fetch" in sys.argv,"--verify" in sys.argv)
