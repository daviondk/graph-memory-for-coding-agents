"""Post-hoc linear zero-only ablation. This control never enumerates competitor pairs."""
from array import array
from collections import Counter,defaultdict,deque
import gzip
import json
import sys
from rivals import HERE,bitmap,key,policies,prepare,reference,save,windows

def cold_index(events,f,groups):
    names=sorted({p for _,seq in events for p in seq});ids={p:i for i,p in enumerate(names)}
    moved=[0]*len(names);pinned=[False]*len(names)
    masks=[(1<<len(events))-1];group_index={}
    for j,g in enumerate(groups):
        masks+= [z^g for z in masks];group_index.update({i:j for i in range(len(events)) if g&(1<<i)})
    for i,(_,seq) in enumerate(events):
        for p in seq:
            if f&(1<<i):pinned[ids[p]]=True
            else:moved[ids[p]]|=1<<group_index[i]
    n=len(masks);full=n-1;first=array("i",[-1])*n;second=array("i",[-1])*n
    leader_mask=array("I",[0])*n;zero=[bytearray(n) for _ in names];prior=prepare(events)
    for d,active_sources in enumerate(masks):
        live=full^d;rank=[ids[p] for p in reference(prior,active_sources)]
        if not rank:continue
        first[d]=rank[0]
        if len(rank)<2:continue
        second[d]=rank[1];leader_mask[d]=(moved[rank[0]]|moved[rank[1]])&live
        immovable=0
        for p in rank:
            zero[p][d]=immovable>=2
            if (moved[p]&live)==0:immovable+=1
    return names,moved,pinned,first,second,leader_mask,zero,full
def search(q,idx):
    names,changed,pinned,first,second,entry,zero,full=idx
    todo=deque([0]);seen=bytearray(full+1);seen[0]=1;n=0;z=zero[q]
    while todo:
        d=todo.popleft();n+=1
        if second[d]==q:return d,n
        live=full^d
        if not pinned[q] and not (changed[q]&live):continue
        if first[d]==q:moves=live&changed[q]
        elif z[d]:continue
        else:moves=entry[d]
        while moves:
            bit=moves&-moves;moves^=bit;child=d|bit
            if not seen[child]:seen[child]=1;todo.append(child)
    return None,n
def main(verify):
    recorded={tuple(v["window"]):v["rows"] for v in json.loads(gzip.decompress((HERE/"all-queries.json.gz").read_bytes()))}
    totals=defaultdict(Counter);output=[]
    for w in windows():
        for mode,f,groups in policies(w):
            ident=key(w,mode);idx=cold_index(w["events"],f,groups);maps=bitmap(w["events"],f,groups)
            rows=recorded[ident];temp=[]
            for j,(p,minimum,old_full,old_first,old_min,n_full,n_first,n_min) in enumerate(rows):
                assert idx[0][j]==p
                mask,n_zero=search(j,idx)
                assert (None if mask is None else mask.bit_count())==minimum and (mask is None or
                    (idx[4][mask]==j and maps[p]&(1<<(idx[-1]^mask))))
                temp.append([p,mask,n_zero])
                status="already" if minimum==0 else "unreachable" if minimum is None else "changeable"
                for label in ("all",status,mode):
                    counter=totals[label]
                    counter.update(queries=1,leaders=n_first,zero=n_zero,rivals=n_min,
                         zero_beats_leaders=int(n_zero<n_first),zero_ties_leaders=int(n_zero==n_first),
                         zero_loses_leaders=int(n_zero>n_first),rivals_beats_zero=int(n_min<n_zero),
                         rivals_ties_zero=int(n_min==n_zero),rivals_loses_zero=int(n_min>n_zero))
            output.append(dict(window=ident,rows=temp))
    save("zero-queries.json.gz",output,verify)
    save("zero-results.json",dict(counts=totals,row_fields=["file","dropped_mask","zero_pops"]),verify)
    print(totals["all"])
if __name__=="__main__":main("--verify" in sys.argv)
