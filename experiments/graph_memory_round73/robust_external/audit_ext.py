"""Independent latest-evidence tie keys, brute-world scores, and scores from frozen labels."""
from collections import Counter
from functools import lru_cache
from math import lcm
import sys
from forecast import HERE,MODES,project_lead,read,sha,store

@lru_cache(maxsize=16384)
def check_votes(history):
    if not history:return {p:[] for p in ("world","full_vote","mean_vote","decay","borda")},[0]*5
    h=len(history);scale=lcm(*(len(s) for s in history));weights=[scale//len(s) for s in history]
    def order(mask,modifier):
        scores=Counter();tie={}
        for i,row in enumerate(history):
            if not (1<<i)&mask:continue
            for j,name in enumerate(row):
                scores[name]+=weights[i]*modifier(i)
                tie[name]=(-i,j)
        return sorted(scores,key=lambda f:(-scores[f],tie[f],f))
    whole=(1<<h)-1
    full=order(whole,lambda i:1)
    mean=order(whole,lambda i:1+int(i==h-1))
    # full_vote is the prescribed secondary key for this new ranking.
    value={f:sum((1<<i)*weights[i] for i,r in enumerate(history) if f in r) for f in full}
    dec=sorted(full,key=lambda f:-value[f])
    borda={f:sum(3-r.index(f) for r in history if f in r[:3]) for f in full}
    bor=sorted(full,key=lambda f:-borda[f])
    mass=Counter();n=vote=visits=0
    for m in range(1<<h):
        if not m&(1<<(h-1)):continue
        n+=1;visits+=sum(len(s) for i,s in enumerate(history) if m&(1<<i))
        cut=order(m,lambda i:1)[:3];vote+=len(cut)
        for f in cut:mass[f]+=6//len(cut)
    world=sorted(full,key=lambda f:-mass[f])
    return dict(world=world[:3],mean_vote=mean[:3],full_vote=full[:3],decay=dec[:3],borda=bor[:3]),[n,vote,visits,sum(map(len,history)),sum(min(3,len(s)) for s in history)]

def run(verify):
    preds=read(HERE/"predictions.json.gz");sources=read(HERE/"sources.json.gz");ys=read(HERE/"actions.json.gz")
    results=read(HERE/"results.json");detail=read(HERE/"per-action.json.gz");record={}
    for pane,srcs in sources.items():
        bykey={(r["id"],r["section"],r["node"]):r for r in preds[pane]};verified=0
        score=Counter();seen=set();action_count=0;aliases=set()
        def verify_at(q,j,i,ancestors,label):
            nonlocal verified,action_count
            r=bykey[q,j,i]
            hist=[]
            for fs,kind,path in ancestors:
                if fs:hist.append(tuple(fs))
                if kind:hist.append((path,))
            history=tuple(hist[-8:]);rank,ops=check_votes(history)
            assert ops==r["cost"] and set(r["pool"])==set(f for e in history for f in e)
            baselines=project_lead.forecast(ancestors)["modes"]
            for typ,out in r["orders"].items():
                assert rank=={m:out[m] for m in rank}
                for m in ("typed","promoted","lru"):assert baselines[typ][m]==out[m]
            verified+=1
            if label:
                k=(q,tuple(r["chain"])) if r["chain"] else (q,j,i)
                if k in seen:return
                seen.add(k);action_count+=1
                typ,gold=label
                for m,top in r["orders"][typ].items():
                    score[(m,1)]+=bool(top and top[0]==gold);score[m,3]+=gold in top
        for src in srcs:
            q=src["id"];y=ys[pane][q]
            if pane=="moatless":
                nodes={n["id"]:n for n in src["nodes"]}
                for i,n in nodes.items():
                    path=[];idx=n["parent"]
                    while idx is not None:
                        a=nodes[idx];t,name=y.get(str(idx),(None,None));path.append((a["fs"],t,name));idx=a["parent"]
                    verify_at(q,0,i,list(reversed(path)),y.get(str(i)))
            else:
                lut={(j,i):(k,p) for j,i,k,p in y}
                for j,sec in enumerate(src["sections"]):
                    if not sec["align"]:continue
                    ns={n["id"]:n for n in sec["nodes"]};anc=[]
                    for pos,i in enumerate(sec["first"]):
                        label=lut.get((j,i))
                        if pos:verify_at(q,j,i,anc,label)
                        anc.append((ns[i]["fs"],*(label or (None,None))))
        assert verified==len(bykey) and action_count==len(detail[pane])
        for m in MODES:
            for k in (1,3):assert score[m,k]==results[pane]["overall"]["modes"][m]["h"+str(k)]
        record[pane]={"prefixes":verified,"conditional_rank_lists_checked":2*8*verified,"actions":action_count,"metric_totals_checked":2*len(MODES)}
    record["digests"]={f:sha(HERE/f) for f in ("results.json","predictions.json.gz","per-action.json.gz","prediction-seal.json")}
    store(HERE/"audit.json",record,verify);print(record)

if __name__=="__main__":run("--verify" in sys.argv)
