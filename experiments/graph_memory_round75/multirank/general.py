"""Independent exact enumerator and directed/unrestricted BFS for a partly withdrawn start."""
from collections import Counter,defaultdict,deque
from fractions import Fraction
from math import lcm
import sys
from panel_general import HERE,choose,read,save
KS=(1,3,5)
def mask_for(fixed,groups,active):
    return fixed|sum(g for i,g in enumerate(groups) if active & (1<<i))
def scalar(events,mask):
    # Independent reference, direct rational sums in reverse input order. Python's
    # stable sort retains first insertion (latest event, earlier position within it).
    scores={}
    for i in reversed(range(len(events))):
        if not mask&(1<<i):continue
        d,seq=events[i]
        for p in seq:scores[p]=scores.get(p,0)+Fraction(1,d)
    return sorted(scores,key=scores.get,reverse=True)
class Prefix:
    def __init__(self,w):
        self.events=w["events"];self.f=w["fixed"];self.gs=w["groups"]
        self.unit=lcm(*(d for d,row in self.events))
        self.mentions=defaultdict(int)
        for j,g in enumerate(self.gs):
            for i,(d,row) in enumerate(self.events):
                if g & (1<<i):
                    for p in row:self.mentions[p]|=1<<j
        self.cache={}
    def rank(self,active):
        if active in self.cache:return self.cache[active]
        state=mask_for(self.f,self.gs,active);keys={}
        for i,(d,seq) in enumerate(self.events):
            if state&(1<<i):
                for pos,p in enumerate(seq):
                    score=keys[p][0] if p in keys else 0
                    keys[p]=(score+self.unit//d,i,-pos)
        out=sorted(keys,key=keys.get,reverse=True);self.cache[active]=out
        return out
def bfs(start,p,k,sys,directed):
    prev={start:None};queue=deque([start]);n=0
    while queue:
        state=queue.popleft();n+=1
        ranked=sys.rank(state)
        if p not in ranked or len(ranked)<k:continue
        ix=ranked.index(p)+1
        if ix==k:
            path=[];child=state
            while prev[child] is not None:
                parent,j=prev[child];path.append(j);child=parent
            return dict(witness_active=state,path=list(reversed(path)),pops=n)
        movable=state
        if directed:
            if ix<k:movable &=sys.mentions[p]
            else:
                leaders=0
                for file in ranked[:k]:leaders|=sys.mentions[file]
                movable&=leaders
        while movable:
            b=movable&-movable;child=state^b;movable^=b
            if child not in prev:prev[child]=(state,b.bit_length()-1);queue.append(child)
    return dict(witness_active=None,path=None,pops=n)
def one(w):
    g=w["groups"];start=((1<<len(g))-1)^w["start_dropped"];p=w["target"]
    assert w["start_dropped"] and (len(g)==1 or start)
    state=start;truth={};nearest={k:None for k in KS}
    while True:
        ranks=scalar(w["events"],mask_for(w["fixed"],g,state));truth[state]=ranks
        location=ranks.index(p)+1 if p in ranks else None
        if location in KS:
            d=(start^state).bit_count();n=nearest[location];nearest[location]=d if n is None else min(d,n)
        if state==0:break
        state=(state-1)&start
    system=Prefix(w);initial=truth[start]
    position=initial.index(p)+1 if p in initial else None
    out=[]
    for k in KS:
        paths={}
        for name,directed in (("full",False),("directed",True)):
            info=bfs(start,p,k,system,directed);path=info["path"];end=info["witness_active"]
            assert (None if path is None else len(path))==nearest[k]
            if path is None:assert end is None
            else:
                active=start;trace=[]
                for j in path:
                    assert active & (1<<j)
                    active^=1<<j
                    trace.append(truth[active].index(p)+1)
                assert active==end and truth[end][k-1]==p and len(set(path))==len(path)
                info["ranks_after"]=trace
            paths[name]=info
        for state,ranks in system.cache.items():assert ranks==truth[state]
        direction="absent" if position is None else "already" if position==k else "above" if position<k else "below"
        out.append(dict(k=k,initial_rank=position,initial_pool=len(initial),direction=direction,distance=nearest[k],search=paths))
    return dict(key=w["sha"],task=w["task"],session=w["session"],run=w["run"],mode=w["mode"],stop=w["stop"],
                target=p,source_events=len(w["events"]),fixed_events=w["fixed"],group_masks=g,start_active_groups=start,
                start_removed_groups=w["start_dropped"],start_active_events=mask_for(w["fixed"],g,start),oracle_worlds=len(truth),queries=out)
def tally(rows):
    cnt=Counter();directions=defaultdict(Counter);dist=Counter()
    for r in rows:
        a=r["search"]["full"]["pops"];b=r["search"]["directed"]["pops"];d=r["distance"]
        status="unsat" if d is None else "zero" if d==0 else "positive"
        cnt.update(cases=1,full_pops=a,directed_pops=b,less=b<a,equal=b==a,more=b>a)
        cnt[status]+=1;directions[r["direction"]][status]+=1;dist[str(d)]+=1
    return dict(counts=dict(cnt),initial_direction=directions,distances=dict(dist))
def main(verify):
    assert read(HERE/"roster.json.gz")==__import__("json").loads(__import__("json").dumps(choose()))
    rows=[one(w) for w in read(HERE/"roster.json.gz")]
    sources={};home=HERE.parents[1]/"graph_memory_round71"
    for run,name in [("2","external_content"),("3","next_read_external"),("4","next_read_replication")]:
        sources[run]=read(home/name/"roster.json.gz")
    # Only the project ID is used, after all forecasts and exhaustive results.
    for r in rows:r["project"]=sources[r["run"]][r["session"]]["project"]
    results=dict(cases=len(rows),tasks=len({r["task"] for r in rows}),projects=len({r["project"] for r in rows}),
                 windows=len({(r["run"],r["session"],r["stop"]) for r in rows}),worlds=sum(r["oracle_worlds"] for r in rows),
                 modes=dict(Counter(r["mode"] for r in rows)),
                 by_k={str(k):tally([q for r in rows for q in r["queries"] if q["k"]==k]) for k in KS})
    save("all-queries.json.gz",rows,verify);save("results.json",results,verify)
    print(results)
if __name__=="__main__":main("--verify" in sys.argv)
