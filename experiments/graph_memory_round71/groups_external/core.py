"""External episode inputs and an exact group-mask oracle independent of the witness algorithm."""
import bisect
import gzip
import json
import math
import sys
from itertools import product
from pathlib import Path
from hashlib import sha256

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
sys.path.insert(0,str(ROUND/"groups"))
sys.path.insert(0,str(ROUND.parent/"graph_memory_round70/necessary"))
from group_rank import extrema
from ranges import bounds

SOURCES={"3":ROUND/"next_read_external","4":ROUND/"next_read_replication"}


def read(path):
    path=Path(path)
    buf=path.read_bytes()
    return json.loads(gzip.decompress(buf) if path.suffix==".gz" else buf)


def save(name,value,verify=False):
    path=HERE/name
    buf=(json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(",",":"))+"\n").encode()
    if verify:
        old=path.read_bytes()
        assert buf==(gzip.decompress(old) if path.suffix==".gz" else old),name
    else:
        path.write_bytes(gzip.compress(buf,mtime=0) if path.suffix==".gz" else buf)


def windows(run):
    p=SOURCES[run]
    source=read(p/"source.json")
    path=p/"episodes.json.gz"
    assert sha256(path.read_bytes()).hexdigest()==source["files"][path.name]
    ep=read(path)
    for sid,v in sorted(ep.items()):
        searches=v["search"]
        ends=sorted(end for _,end,ok,_ in v["reads"] if ok and end is not None)
        assert sorted(searches,key=lambda x:x[1])==searches
        assert len({end for _,end,*_ in searches})==len(searches)
        for stop in range(1,len(searches)+1):
            suffix=searches[max(0,stop-16):stop]
            es=[];bs=[];previous=None
            for j,(_,end,_kind,files) in enumerate(suffix):
                assert files and len(files)==len(set(files))
                phase=bisect.bisect_left(ends,end)
                if phase!=previous:
                    bs.append(0)
                bs[-1]|=1<<j
                previous=phase
                es.append((len(files),files))
            yield dict(run=run,session=sid,task=v["task"],project=v["project"],stop=stop,
                       times=[row[1] for row in suffix],events=es,blocks=bs)


def ranks(es,m):
    unit=math.lcm(*(d for d,_ in es))
    score={};tie={}
    for i,(den,ps) in enumerate(es):
        if m&(1<<i):
            for j,p in enumerate(ps):
                score[p]=score.get(p,0)+unit//den
                tie[p]=(-i,j)
    return sorted(score,key=lambda p:(-score[p],tie[p]))


def enumerate_groups(es,bs,interior=False):
    """Combine exact sums and chronological tie keys, then enumerate all group choices."""
    unit=math.lcm(*(d for d,_ in es)); files=set()
    summaries=[]
    for group in bs:
        votes={}
        for i,(d,paths) in enumerate(es):
            if group>>i&1:
                for pos,p in enumerate(paths):
                    val=votes.get(p,(0,0,0))[0]+unit//d
                    votes[p]=(val,-i,pos)
        files.update(votes); summaries.append(votes)
    n=len(files)
    # Row comprises min rank, max rank, presence count, and the two attaining masks.
    states={p:[n+1,0,0,0,0] for p in files}
    bits=dict.fromkeys(files,0) if interior else None
    rr=1<<(len(bs)-1)
    for free in range(rr):
        active=rr|free; mask=0; scores={}; ties={}
        for j,group in enumerate(bs):
            if active>>j&1:
                mask|=group
                for p,(v,nt,pos) in summaries[j].items():
                    scores[p]=scores.get(p,0)+v
                    ties[p]=min(ties.get(p,(1,0)),(nt,pos))
        order=sorted(scores,key=lambda p:(-scores[p],ties[p]))
        for r,p in enumerate(order,1):
            obj=states[p]; obj[2]+=1
            if r<obj[0]: obj[0],obj[3]=r,mask
            if r>obj[1]: obj[1],obj[4]=r,mask
            if interior: bits[p]|=1<<(r-1)
    out={p:(lo,hi,nseen<rr,b,w) for p,(lo,hi,nseen,b,w) in states.items()}
    return out,bits


def branchable(es,blocks):
    supports={}
    for j,(_,files) in enumerate(es):
        for p in files:supports[p]=supports.get(p,0)|(1<<j)
    mixed=set();max_r=0
    for support in supports.values():
        last_required=(blocks[-1]&support).bit_length()-1
        for anchor in blocks:
            j=(anchor&support).bit_length()-1
            if j<max(0,last_required):continue
            groups={i for i,g in enumerate(blocks[:-1]) if g!=anchor and 0<(g&support)<g and (g&support).bit_length()-1<=j}
            max_r=max(max_r,len(groups));mixed.update(groups)
    return mixed,max_r


def signature(row):
    return sha256(f"R71-groups-time/{row['run']}/{row['session']}/{row['stop']}".encode()).hexdigest()
