"""Independently decode both winning images against literal trace prefixes; verify logged timings."""
from collections import Counter
import gzip
from io import BytesIO
import json
from pathlib import Path
from statistics import median
import zlib
from formats import State,Journal,images


HERE=Path(__file__).resolve().parent
SOURCE=HERE.parents[2]/"graph_memory_round86/adaptive_read/correction"


def load(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())


def parse(blob):
    scheme=blob[0]//2
    raw=zlib.decompress(blob[1:]) if blob[0]%2 else blob[1:]
    stream=BytesIO(raw)
    def take():
        value=0
        for shift in range(0,128,7):
            digit=stream.read(1)[0]
            value+=(digit%128)<<shift
            if digit<128:
                return value
        raise ValueError("invalid varint")
    n=take()
    words=int.from_bytes(stream.read((n*52+7)//8),"little")
    link=[(words>>(i*52)) % (1<<52) for i in range(n)]
    begin,nsource=take(),take()
    assert link==sorted(set(link))
    if scheme<2:
        rows=[]
        confirmed=[]
        prev=0
        for i in range(nsource):
            for _ in range(take()):
                x=take()
                prev+=x//2 if not x%2 else -(x+1)//2
                confirmed.append((prev,link[take()]))
            tag=take()
            if scheme==1 and tag%2:
                rows.append(rows[i-tag//2])
            else:
                rows.append(tuple(link[take()] for _ in range(tag if scheme==0 else tag//2)))
        assert stream.read()==b""
        return begin,rows,confirmed
    search={}
    reads={}
    if scheme==2:
        fidx=-1
        for _ in range(take()):
            fidx+=take()+1
            tup=[take() for _ in range(5)]
            search[link[fidx]]=(nsource-tup[0],*tup[1:])
    else:
        last=0
        for _ in range(take()):
            last+=take()
            width=take()
            pos=0
            for _ in range(take()):
                f=link[take()]
                pos+=take()+1
                best=pos-take()
                count=take()+1
                search[f]=(last,pos,width,best,count)
    key=-1
    for _ in range(take()):
        key+=take()+1
        reads[link[key]]=(take()+1,take())
    assert stream.read()==b""
    return begin,search,reads


def main():
    raw=load(SOURCE/"native.json.gz")
    meta=load(SOURCE/"task_metrics.json.gz")
    saved=load(HERE/"snapshots.json.gz")
    times=load(HERE/"times.json.gz")
    report=load(HERE/"results.json")
    sum_panel={}
    for sid,(rows,reads) in raw.items():
        s,j=State(),Journal()
        panel=meta[sid]["panel"]
        totals=sum_panel.setdefault(panel,Counter())
        prev=-1
        base=rows[0][0] if rows else None
        for k,(tick,row) in enumerate(rows):
            arrivals=sorted((e,b,f) for b,e,f in reads if base<b and prev<=e<tick)
            for e,b,f in arrivals:
                s.confirm(b,f)
                j.confirm(b,f)
            s.write(row)
            j.write(row)
            blobs,_=images(base,s,j)
            costs=[len(blob) for blob in blobs]
            assert saved[sid][k][7:]==costs
            left=min(blobs[:4],key=len)
            right=min(blobs[4:],key=len)
            a,seq,readlog=parse(left)
            b,snap,readstate=parse(right)
            prefix=[tuple(v) for t,v in rows[:k+1]]
            confirmed=[(b,f) for e,b,f in sorted((e,b,f) for b,e,f in reads if base<b and e<tick)]
            assert a==b==base and seq==prefix and readlog==confirmed
            gold={}
            for f in set(v for row in seq for v in row):
                positions=[(i,r.index(f)+1,len(r)) for i,r in enumerate(seq,1) if f in r]
                gold[f]=(*positions[-1],min(p for i,p,n in positions),len(positions))
            assert snap==gold
            assert readstate=={f:(sum(v==f for _,v in confirmed),max(t for t,v in confirmed if v==f))
                              for f in set(v for _,v in confirmed)}
            totals.update(snapshots=1,journal_bytes=len(left),state_bytes=len(right))
            if sid in times:
                tj,ts=times[sid][k]
                totals.update(journal_ns=median(tj),state_ns=median(ts))
            prev=tick
    for p,total in sum_panel.items():
        assert report[p]["snapshots"]==total["snapshots"]
        for key in ("journal_bytes","state_bytes","journal_ns","state_ns"):
            assert report[p]["totals"].get(key,0)==total[key]
    print(sum(z["snapshots"] for z in sum_panel.values()),"trace prefixes independently decoded from winners")


if __name__=="__main__":
    main()
