"""Independent per-request oracle for integer rows, BLOB bytes and persistent pair counts."""
from collections import Counter,defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round61/frontier_proof"))
from check_frames import frame,inner_scoremap,varint


def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def integers(body):
    values=[]
    v=shift=0
    for b in body:
        v|=(b&127)<<shift
        if b&128:
            shift+=7
        else:
            values.append(v)
            v=shift=0
    assert shift==0
    return values


def oracle(items,rows):
    mapping={}
    bodies=[]
    post=defaultdict(list)
    hot=defaultdict(Counter)
    plan=[]
    start=sum(2<=len(names)<=64 for _,names in items)//2
    initial=None
    for t,(sha,names) in enumerate(items):
        if len(names)>64:
            names=[]
        n=len(bodies)
        if n==start and initial is None:
            initial=[len([v for v in post.values() if v]),sum(map(len,hot.values()))]
        if n>=start and len(names)>=2 and t>=64:
            f=mapping.get(names[int(sha,16)%len(names)],-1)
            row=rows[len(plan)]
            assert row[:2]==[n,f]
            req=bytes.fromhex(row[3])
            if not req:
                plan.append(None)
            else:
                opcode=req[4]
                body=integers(req[5:])
                assert body[0]-1==f
                if opcode==4:
                    positive=hot.get(f,{})
                    sorted_vals=sorted(positive.values(),reverse=True)
                    cutoff=sorted_vals[11] if len(sorted_vals)>=12 else 1
                    selected={i:k for i,k in positive.items() if k>=cutoff}
                    reply=frame(0,inner_scoremap(selected))
                    ids=post.get(f,[])
                    old=[1+(len(ids)+399)//400,int(bool(ids))+len(ids),
                         sum(len(varint(j)) for j in ids)+sum(len(varint(i)) for j in ids for i in bodies[j])]
                    mat=[1,len(selected),0]
                else:
                    assert opcode==5 and body[1]==len(body)-2
                    targets=[]
                    last=-1
                    for gap in body[2:]:
                        last+=gap+1
                        targets.append(last)
                    scores=[hot.get(f,{}).get(i,0) for i in targets]
                    reply=frame(0,b"".join(varint(s) for s in scores))
                    lists=[post.get(i,[]) for i in [f,*targets]]
                    old=[(len(lists)+399)//400,sum(bool(v) for v in lists),sum(len(varint(j)) for ids in lists for j in ids)]
                    mat=[(len(targets)+399)//400,sum(bool(s) for s in scores),0]
                assert reply.hex()==row[4]
                plan.append((opcode,len(req),len(reply),old,mat))
        members=[mapping.setdefault(s,len(mapping)) for s in names]
        if len(members)>=2:
            for a in members:
                post[a].append(n)
                for b in members:
                    if b!=a:
                        hot[a][b]+=1
            bodies.append(members)
    assert len(rows)==len(plan)
    return plan,initial,[len([v for v in post.values() if v]),sum(map(len,hot.values()))]


def main():
    raw=read(HERE/"runs.json.gz")
    archives=read(HERE.parent/"point_refill/new-frames.json.gz")["cases"]
    streams=read(HERE.parent/"panel/events.json.gz")
    totals=Counter()
    for repo,stream in streams.items():
        for method in ("frontier","threats"):
            old=archives[f"new/1024/12/{method}/{repo}"]
            plan,mid,end=oracle(stream,old["rows"])
            for b in range(3):
                for i,schema in enumerate(("posting","pair")):
                    measured=raw["runs"][f"{b}/{schema}/{method}/{repo}"]
                    assert measured["initial"]["after"]["rows"]==mid[i]
                    assert measured["final"]["after"]["rows"]==end[i]
                    assert measured["tx"]==old["tx_sha"] and measured["rx"]==old["rx_sha"]
                    for r,op in zip(measured["reads"],plan,strict=True):
                        if op:
                            opcode,req,res,a,mat=op
                            assert r[1:]==[opcode,req,res,*(a if i==0 else mat)]
                            totals["verified_server_exchanges"]+=1
                        else:
                            assert r==[0]*7
                        totals["verified_positions"]+=1
                    totals["replays"]+=1
    print(dict(totals))
    value={"checks":dict(totals),"archive":hashlib.sha256((HERE/"runs.json.gz").read_bytes()).hexdigest()}
    path=HERE/"audit.json"
    if "--verify" in sys.argv:
        assert read(path)==value
    else:
        path.write_text(json.dumps(value,indent=2,sort_keys=True)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
