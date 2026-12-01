"""Independently reconstruct ranks from event paths with Fraction arithmetic."""
import argparse
from collections import Counter
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
from statistics import fmean

HERE=Path(__file__).resolve().parent
R63=HERE.parent
R62=R63.parent/"graph_memory_round62"
NAMES=("anchor8","size","age","size_age","small8","rotated","observation","double","square")


def read(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def check(stream,captured,mode,old):
    valid=[names if len(names)<=64 else [] for _,names in stream]
    fence=sum(len(e)>1 for e in valid)//2
    measured=iter(captured["raw_queries"][mode])
    counter=Counter()
    lookup={}
    prior_multi=0
    values=[]
    for step,((sha,current),names) in enumerate(zip(stream,valid,strict=True)):
        if step>=64 and prior_multi>=fence and len(names)>1:
            row=next(measured)
            code=sha if mode=="B" else sha256(("rank62-alt:"+sha).encode()).hexdigest()
            f=names[int(code,16)%len(names)]
            assert (row["sha"],row["anchor"],row["step"],row["prefix"],row["id"])==(sha,f,step,prior_multi,lookup.get(f,-1))
            previous=valid[:step]
            slot=[j for j,ev in enumerate(previous) if f in ev][-8:]
            sizes=[len(valid[j]) for j in slot]
            assert slot==row["history"] and sizes==row["sizes"]
            recent=Counter(x for ev in previous[-32:] for x in ev)
            targets=[x for x in names if x!=f]
            assert targets==row["targets"] and sorted(lookup[x] for x in targets if x in lookup)==row["visible"]
            factors=[Fraction(1,m-1) for m in sizes if m>1]
            rotated=iter(factors[1:]+factors[:1])
            score=[Counter() for _ in NAMES]
            for i,j in enumerate(slot):
                e=valid[j]
                m=sizes[i]
                if m<2:
                    continue
                q=Fraction(1,m-1)
                age=Fraction(3,4)**(len(slot)-i-1)
                contrib=(1,q,age,age*q,int(m<=8),next(rotated),Fraction(1,m),q/m,q*q)
                for x in e:
                    if x==f:
                        continue
                    for sc,v in zip(score,contrib,strict=True):
                        sc[x]+=v
            expected_pool=[n for n in lookup if n!=f]
            assert len(expected_pool)==row["pool"]
            by_prior=sorted(expected_pool,key=lambda x:(-recent[x],lookup[x]))
            rewards=[]
            for idx,sc in enumerate(score):
                # Stable sort on the independent prior ordering. One policy at a time.
                order=sorted(by_prior,key=lambda x:sc.get(x,0),reverse=True)[:8]
                assert [lookup[x] for x in order]==row["ranks"][idx]
                successes=[j for j,p in enumerate(order,1) if p in targets]
                first=successes[0] if successes else 0
                assert [len(successes),first]==row["graded"][idx]
                rewards.append([len(successes)/len(targets),bool(successes),1/first if first else 0])
            values.append(rewards)
            if old is not None:
                saved=old[sha]
                assert row["id"]==saved["anchor_id"] and row["ranks"][0]==saved["orders"][0]
                counter["archived_parent_checks"]+=1
            if len(set(factors))<=1:
                assert all(row["ranks"][i]==row["ranks"][0] for i in (1,5,6,7,8))
                counter["constant_size_invariants"]+=1
            counter.update(queries=1,verified_rank_lists=len(NAMES))
        for x in names:
            if x not in lookup:
                lookup[x]=len(lookup)
        prior_multi+=int(len(names)>1)
    assert next(measured,None) is None and list(lookup)==captured["paths"]
    if not values:
        return None,counter
    results={m:dict(zip(("recall","hit","rr"),[fmean(v[i][j] for v in values) for j in range(3)]))
             for i,m in enumerate(NAMES)}
    return results,counter


def verify(fresh):
    tag="fresh" if fresh else "development"
    data=read(HERE/(tag+"-rows.json.gz"))
    stats=read(HERE/(tag+"-results.json"))
    assert data["method_order"]==list(NAMES)
    historical={}
    if not fresh:
        for name in ("development","fresh"):
            previous=read(R62/"online_ranking"/(name+"-rows.json.gz"))["cases"]
            for mode,repos in previous.items():
                for project,obj in repos.items():
                    historical[mode,project]={v["sha"]:v for v in obj["rows"] if v["measured"]}
    total=Counter()
    for panel,digest in data["sources"].items():
        source=(R63 if fresh else R62)/panel/"events.json.gz"
        assert sha256(source.read_bytes()).hexdigest()==digest
        for repo,stream in read(source).items():
            for mode in ("B","alt"):
                actual=stats[mode][panel]["projects"][repo]
                scores,c=check(stream,data["repositories"][repo],mode,historical.get((mode,repo)))
                total.update(c)
                assert (actual["methods"] if actual else None)==scores
    return dict(total)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--fresh",action="store_true")
    p.add_argument("--verify",action="store_true")
    a=p.parse_args()
    evidence=verify(a.fresh)
    out=HERE/(("fresh" if a.fresh else "development")+"-audit.json")
    if a.verify:
        assert read(out)==evidence
    else:
        out.write_bytes((json.dumps(evidence,sort_keys=True,indent=2)+"\n").encode())
    print(evidence)
