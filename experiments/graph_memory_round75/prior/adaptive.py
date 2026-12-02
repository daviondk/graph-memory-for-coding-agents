"""Compare two exact breadth-first searches with a shared precomputed rank oracle."""
from collections import Counter, defaultdict, deque
import gzip
import json
import sys
from scope import HERE, bitmap, key, policies, prepare, reference, windows


def visit(p,full,changed,pinned,lead,runner,two_groups,directed):
    seen=bytearray(full+1);seen[0]=1
    queue=deque([0])
    n=0
    while queue:
        dropped=queue.popleft()
        n+=1
        if runner[dropped]==p:
            return dropped.bit_count(),n
        live_groups=full^dropped
        if p not in pinned and not (changed[p]&live_groups):
            continue
        if directed:
            live_groups &= changed[p] if lead[dropped]==p else two_groups[dropped]
        while live_groups:
            bit=live_groups & -live_groups
            child=dropped|bit
            if not seen[child]:
                seen[child]=1
                queue.append(child)
            live_groups-=bit
    return None,n


def analyze(w,m,f,groups):
    es=w["events"];nworlds=1<<len(groups);full=nworlds-1
    src_all=(1<<len(es))-1;prior=prepare(es)
    pinned={p for i,(_,row) in enumerate(es) if f&(1<<i) for p in row}
    changed=defaultdict(int)
    for j,g in enumerate(groups):
        for i,(_,row) in enumerate(es):
            if g&(1<<i):
                for p in row:changed[p]|=1<<j
    exact=bitmap(es,f,groups)
    lead=[];runner=[];two_groups=[];dropped_events=[0]
    for g in groups:dropped_events += [v|g for v in dropped_events]
    for removed in dropped_events:
        order=reference(prior,src_all^removed)
        first=order[0] if order else None
        next_file=order[1] if len(order)>1 else None
        lead.append(first);runner.append(next_file);two_groups.append(changed[first]|changed[next_file])
    nearest={}
    for p,support in exact.items():
        best=None
        while support:
            bit=support & -support
            dist=(full^(bit.bit_length()-1)).bit_count()
            best=dist if best is None else min(best,dist)
            support-=bit
        nearest[p]=best
    bucket=defaultdict(Counter)
    for p in exact:
        x,nx=visit(p,full,changed,pinned,lead,runner,two_groups,False)
        y,ny=visit(p,full,changed,pinned,lead,runner,two_groups,True)
        assert x==y==nearest[p],(key(w,m),p)
        label="unreachable" if x is None else "already_second" if x==0 else "changeable"
        for band in ["all",label]:
            bucket[band].update(files=1,full_bfs=nx,directed_bfs=ny,
                                directed_less=ny<nx,equal=ny==nx,directed_more=ny>nx)
    return {"visit":key(w,m),"task":w["task"],"groups":len(groups),"worlds":nworlds,"counts":dict(bucket)}


def main():
    rows=[];stats=defaultdict(lambda:defaultdict(Counter))
    for w in windows():
        for m,f,groups in policies(w):
            row=analyze(w,m,f,groups);rows.append(row)
            for label in ["all",("g>=9" if len(groups)>=9 else "g<=8"),"run"+w["run"]+"/"+m]:
                for group,counts in row["counts"].items():
                    stats[label][group].update(counts)
    out=dict(counts=stats,windows=len(rows),prepared_worlds=sum(r["worlds"] for r in rows))
    for filename,blob in [("adaptive-results.json",(json.dumps(out,sort_keys=True,indent=2)+"\n").encode()),
                         ("adaptive-per-window.json.gz",gzip.compress(json.dumps(rows,sort_keys=True,separators=(",",":")).encode(),mtime=0))]:
        if "--verify" in sys.argv:assert (HERE/filename).read_bytes()==blob
        else:(HERE/filename).write_bytes(blob)
    print(stats["all"],len(rows))


if __name__=="__main__":main()
