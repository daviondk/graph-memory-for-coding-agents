"""Causal multi-scale rank fusion on the two known panels and one separate confirmation."""
import argparse
from collections import Counter, defaultdict, deque
from hashlib import sha256
import gzip
import json
from math import lcm
from pathlib import Path
from random import Random
from statistics import fmean

HERE=Path(__file__).resolve().parent
PROTO="23804e1c575aba52bd6b0bef3efd26aea9d35f54930459584ca53ade330dc7fa"
WEIGHTS=(0,1,2,3,4)
PREFERENCE=(2,1,3,0,4)
METHODS=("anchor8","blend25","blend50","blend75","graph","global","adaptive")
METRICS=("recall","hit","rr")
RRF_UNIT=lcm(*range(9,25))
RECALL_UNIT=lcm(*range(1,64))


def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def write(p,obj):
    data=json.dumps(obj,sort_keys=True,indent=None if p.suffix==".gz" else 2,
                    separators=(",",":") if p.suffix==".gz" else None).encode()
    p.write_bytes(gzip.compress(data,mtime=0) if p.suffix==".gz" else data+b"\n")


def parents(pool,counts,short,incident):
    def top(scores):
        return sorted(pool,key=lambda f:(-scores.get(f,0),-short[f],f))[:16]
    return top(counts),top(incident)


def fuse(left,right,short):
    a={f:RRF_UNIT//(8+r) for r,f in enumerate(left,1)}
    b={f:RRF_UNIT//(8+r) for r,f in enumerate(right,1)}
    pool=set(a)|set(b)
    return [sorted(pool,key=lambda f:(-w*a.get(f,0)-(4-w)*b.get(f,0),-short[f],f))[:8]
            for w in WEIGHTS]


def choices(global_rewards,local_rewards):
    all_scores=[sum(row[w] for row in global_rewards) for w in WEIGHTS]
    local_scores=[sum(row[w] for row in local_rewards) for w in WEIGHTS]
    adjusted=[v*len(global_rewards)+8*all_scores[w] for w,v in enumerate(local_scores)]
    return (max(PREFERENCE,key=lambda w:all_scores[w]), max(PREFERENCE,key=lambda w:adjusted[w]))


def select(sha,n,mode):
    if mode=="B":
        return int(sha,16)%n
    data=("rank62-alt:"+sha).encode("ascii")
    return int.from_bytes(sha256(data).digest(),"big")%n


def test_rank(order,seen,ntarget):
    hits=[j for j,f in enumerate(order,1) if f in seen]
    return [len(hits)/ntarget,int(bool(hits)),1/hits[0] if hits else 0.0]


def study(stream,mode):
    fence=sum(2<=len(names)<=64 for _,names in stream)//2
    pairs=defaultdict(Counter)
    last8=defaultdict(lambda:deque(maxlen=8))
    global_rewards=deque(maxlen=32)
    local_rewards=defaultdict(lambda:deque(maxlen=8))
    recent=deque(maxlen=32)
    ids,rows={},[]
    prefix=0
    for t,(sha,raw_paths) in enumerate(stream):
        paths=raw_paths if len(raw_paths)<=64 else []
        if t>=64 and len(paths)>=2:
            index=select(sha,len(paths),mode)
            name=paths[index]
            f=ids.get(name,-1)
            freq=Counter(x for h in recent for x in h)
            short_anchor=Counter(x for h in last8.get(f,()) for x in h)
            pool=[i for i in range(len(ids)) if i!=f]
            left,right=parents(pool,pairs.get(f,{}),freq,short_anchor)
            orders=fuse(left,right,freq)
            glob,adaptive=choices(global_rewards,local_rewards[name])
            # Only after all decisions have been committed are current labels examined.
            others=[p for p in paths if p!=name]
            visible={ids[p] for p in others if p in ids}
            metrics=[test_rank(order,visible,len(others)) for order in orders]
            rewards=[len(set(order)&visible)*(RECALL_UNIT//len(others)) for order in orders]
            rows.append(dict(step=t,prefix=prefix,sha=sha,measured=prefix>=fence,anchor=name,anchor_id=f,
                             pool=len(pool),targets=others,visible=sorted(visible),parents=[left,right],
                             orders=orders,global_choice=glob,choice=adaptive,metrics=metrics,
                             prior_labels=[len(global_rewards),len(local_rewards[name])]))
            global_rewards.append(rewards)
            local_rewards[name].append(rewards)
        values=[ids.setdefault(p,len(ids)) for p in paths]
        for x in values:
            if len(values)>=2:
                pairs[x].update(values)
            last8[x].append(values)
        recent.append(values)
        prefix+=int(len(paths)>=2)
    return dict(paths=list(ids),rows=rows)


def metrics(rows):
    if not rows:
        return None
    cols={m:[] for m in METHODS}
    counts=Counter()
    for r in rows:
        allvals=r["metrics"]
        for m,w in zip(METHODS,[*WEIGHTS,r["global_choice"],r["choice"]],strict=True):
            cols[m].append(allvals[w])
        counts[r["choice"]]+=1
    return dict(n=len(rows),weights=[counts[w] for w in WEIGHTS],
                metrics={m:{v:fmean(row[j] for row in col) for j,v in enumerate(METRICS)}
                         for m,col in cols.items()})


def bounds(ds):
    rng=Random(62028)
    values=sorted(fmean(rng.choices(ds,k=len(ds))) for _ in range(10000))
    def q(p):
        t=p*(len(values)-1)
        i=int(t)
        return values[i]+(t-i)*(values[i+1]-values[i])
    return [q(.025),q(.975)]


def summary(data):
    all_modes={}
    for mode,cases in data.items():
        by_panel={}
        for panel in dict.fromkeys([v["panel"] for v in cases.values()] + ["all"]):
            select_cases={r:v for r,v in cases.items() if panel=="all" or v["panel"]==panel}
            rows={r:[z for z in v["rows"] if z["measured"]] for r,v in select_cases.items()}
            projects={r:metrics(rr) for r,rr in rows.items()}
            populated=[v["metrics"] for v in projects.values() if v]
            pooled=metrics([z for rr in rows.values() for z in rr])
            if not populated:
                by_panel[panel]=dict(projects=projects,pooled=pooled)
                continue
            equal={m:{k:fmean(s[m][k] for s in populated) for k in METRICS} for m in METHODS}
            deltas={}
            for comparator in ("anchor8","graph","blend50","global"):
                ds=[s["adaptive"]["recall"]-s[comparator]["recall"] for s in populated]
                entry=dict(project=fmean(ds),query=pooled["metrics"]["adaptive"]["recall"]-pooled["metrics"][comparator]["recall"],
                           win=sum(v>0 for v in ds),tie=sum(v==0 for v in ds),loss=sum(v<0 for v in ds))
                if comparator=="anchor8":
                    entry["project_boot95"]=bounds(ds)
                deltas[comparator]=entry
            other=data["alt" if mode=="B" else "B"]
            overlap=0
            for r,rr in rows.items():
                second=[z for z in other[r]["rows"] if z["measured"]]
                for x,y in zip(rr,second,strict=True):
                    assert x["sha"]==y["sha"]
                    overlap+=int(x["anchor"]!=y["anchor"])
            by_panel[panel]=dict(projects=projects,pooled=pooled,equal_projects=equal,
                                 different_anchor=overlap,paired=deltas)
        all_modes[mode]=by_panel
    return all_modes


def run(groups):
    raw={"B":{},"alt":{}}
    source={}
    old=read(HERE.parent/"quality"/"predictions.json.gz")["repositories"]
    checks=0
    for panel in groups:
        fp=HERE.parent/panel/"events.json.gz"
        source[panel]=sha256(fp.read_bytes()).hexdigest()
        for repo,stream in read(fp).items():
            for mode in raw:
                case=study(stream,mode)
                case.update(panel=panel,head=stream[-1][0])
                raw[mode][repo]=case
                if panel=="rank_panel" or mode!="B":
                    continue
                prev=old[repo]["rows"]
                for r,z in zip((r for r in case["rows"] if r["measured"]),prev,strict=True):
                    assert r["sha"]==z["sha"] and r["anchor"]==z["anchor"]
                    for pos,name in ((0,"anchor8"),(4,"graph")):
                        assert r["orders"][pos]==[p[0] for p in z["ranks"][name]]
                        assert r["metrics"][pos]==z["metrics"][name]
                        checks+=1
    return dict(cases=raw,sources=source,previous_parent_checks=checks,protocol=PROTO)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fresh",action="store_true")
    p.add_argument("--verify",action="store_true")
    args=p.parse_args()
    assert sha256((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==PROTO
    tag="fresh" if args.fresh else "development"
    data=run(("rank_panel",) if args.fresh else ("panel","confirmation"))
    results=summary(data["cases"])
    for name,obj in ((f"{tag}-rows.json.gz",data),(f"{tag}-results.json",results)):
        if args.verify:
            assert read(HERE/name)==obj
        else:
            write(HERE/name,obj)
    print(tag,"queries each selection:",results["B"]["all"]["pooled"]["n"])
