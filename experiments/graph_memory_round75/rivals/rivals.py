"""Minimum support union among two currently stronger files; all archived rank-two queries."""
from array import array
from collections import Counter, defaultdict,deque
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"prior"))
from scope import bitmap,policies,reference,prepare,windows,key
PLANS=("full","leaders","rivals")
def save(name,v,verify):
    file=HERE/name;raw=json.dumps(v,ensure_ascii=True,sort_keys=True,indent=None if name.endswith(".gz") else 2).encode()
    if name.endswith(".gz"):
        if verify:assert gzip.decompress(file.read_bytes())==raw,name
        else:file.write_bytes(gzip.compress(raw,mtime=0))
    else:
        raw+=b"\n"
        if verify:assert file.read_bytes()==raw,name
        else:file.write_bytes(raw)
def make(events,f,groups):
    n=1<<len(groups);names=sorted({p for _,seq in events for p in seq});ids={p:i for i,p in enumerate(names)}
    moved=[0]*len(names);pinned=[False]*len(names)
    for i,(_,row) in enumerate(events):
        if f&(1<<i):
            for p in row:pinned[ids[p]]=True
    for j,g in enumerate(groups):
        for i,(_,row) in enumerate(events):
            if g&(1<<i):
                for p in row:moved[ids[p]]|=1<<j
    refs=prepare(events);full=n-1;event_full=(1<<len(events))-1;drop_events=[0]
    for g in groups:drop_events += [z|g for z in drop_events]
    first=array("i",[-1])*n;second=array("i",[-1])*n;lead_groups=array("I",[0])*n
    best=[array("I",[0])*n for _ in names];world=Counter()
    for d,eg in enumerate(drop_events):
        rank=[ids[p] for p in reference(refs,event_full^eg)];active=full^d
        if not rank:continue
        first[d]=rank[0]
        if len(rank)<2:continue
        second[d]=rank[1];old=(moved[rank[0]]|moved[rank[1]])&active;lead_groups[d]=old
        ranksupport=[moved[p]&active for p in rank]
        winner=old;size=old.bit_count();pair=(0,1);old_count=size
        for j in range(2,len(rank)):
            # Best over the prefix of j higher ranked files, before adding file j.
            best[rank[j]][d]=winner
            world["contexts"]+=1
            if size<old_count:world["smaller"]+=1
            if not winner:
                world["empty"]+=1
                if old:world["new_empty"]+=1
            if not winner or j+1==len(rank):continue
            add=ranksupport[j]
            for i in range(j):
                candidate=ranksupport[i]|add;cost=candidate.bit_count()
                if cost<size or (cost==size and (i,j)<pair):
                    size=cost;winner=candidate;pair=(i,j)
    return dict(names=names,ids=ids,first=first,second=second,moved=moved,pinned=pinned,old=lead_groups,
                best=best,full=full,local=world,drop_events=drop_events,refs=refs,event_full=event_full)
def bfs(p,index,mode,find_example=False):
    first=index["first"];second=index["second"];full=index["full"];old=index["old"];moves=index["best"][p]
    own=index["moved"][p];fixed=index["pinned"][p];seen=bytearray(full+1);seen[0]=1;queue=deque([0])
    count=0;local=[0,0,0];ex=None
    while queue:
        dropped=queue.popleft();count+=1
        if second[dropped]==p:return dropped,count,local,ex
        free=full^dropped
        if not fixed and not (free&own):continue
        allowed=free
        if mode!="full":
            if first[dropped]==p:allowed &=own
            elif mode=="leaders":allowed=old[dropped]
            else:
                allowed=moves[dropped]
                local[0]+=1
                if allowed.bit_count()<old[dropped].bit_count():
                    local[1]+=1
                    if not allowed:local[2]+=1
                    if find_example and ex is None:ex=dropped
        while allowed:
            bit=allowed&-allowed;child=dropped|bit;allowed^=bit
            if not seen[child]:seen[child]=1;queue.append(child)
    return None,count,local,ex
def example(w,mode,groups,names,p,idx,row):
    q=idx["ids"][p]
    _,_,_,drop=bfs(q,idx,"rivals",True)
    result=dict(window=key(w,mode),task=w["task"],target=p,row=row,free_groups=groups)
    if drop is None:return result
    rank=reference(idx["refs"],idx["event_full"]^idx["drop_events"][drop]);k=rank.index(p)
    higher=rank[:k];live=idx["full"]^drop
    supports={x:idx["moved"][idx["ids"][x]]&live for x in higher}
    size,i,j,mask=min(((supports[a]|supports[b]).bit_count(),i,j,supports[a]|supports[b])
                      for i,a in enumerate(higher) for j,b in enumerate(higher) if i<j)
    assert mask==idx["best"][q][drop]
    result["first_strictly_smaller"]=dict(removed_mask=drop,rank=k+1,leaders=higher[:2],
        higher_files=higher,pair=[higher[i],higher[j]],pair_ranks=[i+1,j+1],leading_mask=idx["old"][drop],chosen_mask=mask)
    return result
def analyze():
    allrows=[];buckets=defaultdict(Counter);scopes=Counter();visits=Counter();best_gain=None;worst_loss=None
    worlds=0;seen_tasks=set();sessions=set();actual_windows=set()
    for w in windows():
        for mode,f,groups in policies(w):
            ev=w["events"];idx=make(ev,f,groups);maps=bitmap(ev,f,groups);full=idx["full"]
            nearest={};nworld=full+1;worlds+=nworld
            for dropped,runner in enumerate(idx["second"]):
                if runner<0:continue
                p=idx["names"][runner]
                assert maps[p] & (1<<(full^dropped))
                d=dropped.bit_count()
                if p not in nearest or d<nearest[p]:nearest[p]=d
            assert sum(v.bit_count() for v in maps.values())==sum(r>=0 for r in idx["second"])
            assert set(nearest)=={p for p,mask in maps.items() if mask}
            k=key(w,mode);rows=[];scopes.update(idx["local"]);seen_tasks.add(w["task"]);sessions.add(w["session"]);actual_windows.add((w["run"],w["session"],w["stop"]))
            for p in idx["names"]:
                q=idx["ids"][p];distance=nearest.get(p)
                masks=[];pops=[]
                for name in PLANS:
                    ans,count,local,_=bfs(q,idx,name)
                    assert (None if ans is None else ans.bit_count())==distance
                    if ans is not None:assert idx["second"][ans]==q and maps[p]&(1<<(full^ans))
                    if name=="rivals":visits.update(behind=local[0],smaller=local[1],new_empty=local[2])
                    masks.append(ans);pops.append(count)
                rr=[p,distance,*masks,*pops];rows.append(rr)
                total,leader,ours=pops;gain=leader-ours
                status="unreachable" if distance is None else "already" if distance==0 else "changeable"
                b="0-1" if len(groups)<2 else "2-4" if len(groups)<5 else "5-8" if len(groups)<9 else "9-15"
                H=len(ev);hb="1-4" if H<=4 else "5-8" if H<=8 else "9-12" if H<=12 else "13-16"
                for label in ("all",status,"run"+w["run"]+"/"+mode,mode,"g"+b,"H"+hb):
                    cc=buckets[label]
                    cc.update(queries=1,full=total,leaders=leader,rivals=ours,wins=int(gain>0),losses=int(gain<0),ties=int(gain==0))
                identifier=(*k,p)
                cmp=(-gain,identifier)
                if gain>0 and (best_gain is None or cmp<best_gain[0]):
                    best_gain=(cmp,example(w,mode,groups,idx["names"],p,idx,rr))
                cmp=(gain,identifier)
                if gain<0 and (worst_loss is None or cmp<worst_loss[0]):
                    worst_loss=(cmp,example(w,mode,groups,idx["names"],p,idx,rr))
            allrows.append(dict(window=k,task=w["task"],num_groups=len(groups),events=len(ev),rows=rows))
    old=json.loads((HERE.parent/"prior/adaptive-results.json").read_bytes())["counts"]["all"]["all"];allb=buckets["all"]
    assert worlds==167444 and len(allrows)==2259 and allb["queries"]==30071
    assert (allb["full"],allb["leaders"])==(old["full_bfs"],old["directed_bfs"])
    result=dict(tasks=len(seen_tasks),sessions=len(sessions),actual_windows=len(actual_windows),
                policy_windows=len(allrows),worlds=worlds,counts=buckets,local_all_world_queries=scopes,local_visited_rivals=visits,
                row_fields=["file","minimum","full_dropped","leaders_dropped","rivals_dropped","full_pops","leaders_pops","rivals_pops"])
    return result,allrows,dict(largest_gain=best_gain[1] if best_gain else None,largest_loss=worst_loss[1] if worst_loss else None)
if __name__=="__main__":
    result,rows,examples=analyze();verify="--verify" in sys.argv
    save("results.json",result,verify);save("all-queries.json.gz",rows,verify);save("examples.json",examples,verify)
    print(result["counts"]["all"],result["local_all_world_queries"],result["local_visited_rivals"])
