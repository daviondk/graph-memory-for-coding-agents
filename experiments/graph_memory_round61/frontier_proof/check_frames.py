"""Audit actual RPC bytes, positive frontier and SQL byte counts from frozen Git paths."""
from collections import Counter, defaultdict, deque
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
CACHE=HERE.parent/"frontier_cache"
PANELS={"r60":EXP/"graph_memory_round60/panel/events.json.gz","r59":EXP/"graph_memory_round59/holdout/events.json.gz"}


def varint(x):
    out=bytearray()
    while x>=128:
        out.append((x%128)+128)
        x//=128
    out.append(x)
    return bytes(out)


def inner_scoremap(scores):
    ordered=sorted(scores)
    flat=varint(2*len(ordered))
    groups=defaultdict(list)
    for prev,i in zip([-1]+ordered,ordered):
        flat+=varint(i-1-prev)+varint(scores[i])
        groups[scores[i]].append(i)
    grp=varint(2*len(groups)+1)
    values=sorted(groups)
    for prev,score in zip([0]+values,values):
        members=groups[score]
        grp+=varint(score-1-prev)
        deltas=b"".join(varint(i-1-previous) for previous,i in zip([-1]+members,members))
        sparse=varint(2*len(members))+deltas
        span=(members[-1]-members[0])//8+1
        mask=sum(1<<(i-members[0]) for i in members)
        dense=varint(2*len(members)+1)+varint(members[0])+varint(span)+mask.to_bytes(span,"little")
        grp+=min((sparse,dense),key=len)
    return min((flat,grp),key=len)


def frame(tag,body):
    return (len(body)+1).to_bytes(4,"big")+bytes([tag])+body


def oracle(items):
    mapping={}
    postings=defaultdict(list)
    bodies=[]
    recent=deque(maxlen=32)
    cut=sum(2<=len(names)<=64 for _,names in items)//2
    checks=[]
    rank_hash=hashlib.sha256()
    for t,(sha,names) in enumerate(items):
        names=names if len(names)<=64 else []
        if len(bodies)>=cut and t>=64 and len(names)>=2:
            f=mapping.get(names[int(sha,16)%len(names)],-1)
            ids=postings[f]
            scores=Counter(i for j in ids for i in bodies[j] if i!=f)
            freq=Counter(i for window in recent for i in window)
            rank=sorted((i for i in range(len(mapping)) if i!=f),
                        key=lambda i:(-scores[i],-freq[i],i))[:8]
            rank_hash.update((json.dumps([(i,scores[i]) for i in rank],separators=(",",":"))+"\n").encode())
            floor=sorted(scores.values(),reverse=True)[7] if len(scores)>=8 else 1
            limited={i:s for i,s in scores.items() if s>=floor}
            sql=dict(posting_bytes=sum(len(varint(j)) for j in ids),
                     body_bytes=sum(len(varint(i)) for j in ids for i in bodies[j]),
                     body_calls=(len(ids)+399)//400,posting_calls=1,posting_rows=int(bool(ids)),body_rows=len(ids))
            checks.append((f,len(bodies),frame(4,varint(f+1)),frame(0,inner_scoremap(limited)),
                           frame(0,inner_scoremap(scores)),sql))
        codes=tuple(mapping.setdefault(n,len(mapping)) for n in names)
        recent.append(codes)
        if len(codes)>=2:
            for i in codes:
                postings[i].append(len(bodies))
            bodies.append(codes)
    return checks,rank_hash.hexdigest()


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()))


def main():
    raw=read(CACHE/"frames.json.gz")
    published=json.loads((CACHE/"results.json").read_bytes())
    protocol=hashlib.sha256((CACHE/"PROTOCOL.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()
    assert protocol==raw["protocol"] and protocol=="f8ccb5ac151584b22b5e84384cd46bbdf153287d4916f3a1dde0ac5e44a21b6c"
    schedules={}
    for group,path in PANELS.items():
        assert raw["sources"][group]==hashlib.sha256(path.read_bytes()).hexdigest()
        for repo,stream in read(path).items():
            schedules[group,repo]=oracle(stream)
    groups=defaultdict(Counter)
    count=Counter()
    for key,case in raw["cases"].items():
        panel,cap,method,repo=key.split("/",3)
        checks,h=schedules[panel,repo]
        assert case["rank_sha"]==h
        count["replays"]+=1
        tx,rx=hashlib.sha256(),hashlib.sha256()
        metrics=Counter()
        for (f,t,req,reply,full,sql),row in zip(checks,case["records"],strict=True):
            count["checked_read_positions"]+=1
            assert (f,t)==(row["anchor"],row["prefix"])
            assert 0<=row["resident"]<=int(cap)
            metrics["queries"]+=1
            if row["reason"]=="local":
                assert row["req"]==row["reply"]=="" and "sql" not in row
                continue
            assert bytes.fromhex(row["req"])==req
            message=full if method=="full_map" else reply
            assert bytes.fromhex(row["reply"])==message
            assert all(sql[k]==row["sql"].get(k,0) for k in sql)
            metrics.update(request=len(req),reply=len(message),calls=1,wire=len(req)+len(message),
                           sql_bytes=sql["body_bytes"]+sql["posting_bytes"],
                           sql_calls=sql["body_calls"]+sql["posting_calls"])
            tx.update(req)
            rx.update(message)
            count["checked_roundtrips"]+=1
        assert tx.hexdigest()==case["tx_sha"] and rx.hexdigest()==case["rx_sha"]
        group=panel+"/"+cap+"/"+method
        assert all(published[group]["projects"][repo].get(k,0)==v for k,v in metrics.items())
        groups[group].update(metrics)
    for g,stats in groups.items():
        assert all(published[g]["totals"].get(k,0)==v for k,v in stats.items())
    result=dict(sha256_frames=hashlib.sha256((CACHE/"frames.json.gz").read_bytes()).hexdigest(),
                protocol_lf=protocol,counts=dict(count),groups=groups)
    path=HERE/"frames-audit.json"
    if "--verify" in sys.argv:
        assert json.loads(path.read_bytes())==result
    else:
        path.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(dict(count),{g:s["wire"] for g,s in groups.items() if g.startswith("r60/1024/")})


if __name__=="__main__":
    main()
