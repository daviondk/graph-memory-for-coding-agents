"""Replay six paired incident-event voting rules on chronological co-change queries."""
import argparse
import json
from collections import Counter, defaultdict, deque
from hashlib import sha256
from math import lcm
from pathlib import Path
import sys
from random import Random
from statistics import fmean

HERE = Path(__file__).resolve().parent
R63 = HERE.parent
R62 = R63.parent / "graph_memory_round62"
sys.path.insert(0,str(R62/"online_ranking"))
from rank import read, select, write

PROTOCOL = "2eb761558e3fd8120a222ec1760fa1bce6706a8aab5017624791ed84c96a3e5f"
EXTRA_PROTOCOL = "676ae0fd0e0cf6d12eed3c503046c5604d65892d82301f2bbdc60d51eab10c9b"
METHODS = ("anchor8","size","age","size_age","small8","rotated","observation","double","square")
UNIT = lcm(*range(1,65))
METRICS = ("recall","hit","rr")


def weights(history):
    votes = [i for i,(_,group) in enumerate(history) if len(group) > 1]
    result = []
    for pos,i in enumerate(votes):
        age = len(history) - 1 - i
        size = len(history[i][1])
        next_size = len(history[votes[(pos+1) % len(votes)]][1])
        time_weight = 3**age * 4**(7-age)
        size_weight = UNIT // (size-1)
        result.append((i,(1,size_weight,time_weight,size_weight*time_weight,
                           int(size<=8),UNIT//(next_size-1),UNIT//size,
                           (UNIT//size)*size_weight,size_weight**2)))
    return result


def rankings(history, prior, catalog_size, anchor):
    scores = [Counter() for _ in METHODS]
    for i, amount in weights(history):
        for other in history[i][1]:
            if other != anchor:
                for s,w in zip(scores,amount,strict=True):
                    s[other] += w
    pool = [i for i in range(catalog_size) if i!=anchor]
    return [sorted(pool,key=lambda i:(-s[i],-prior[i],i))[:8] for s in scores]


def play(stream):
    fence=sum(2<=len(names)<=64 for _,names in stream)//2
    recent=deque(maxlen=32)
    histories=defaultdict(lambda:deque(maxlen=8))
    ids={}
    result={"B":[],"alt":[]}
    count=0
    for step,(sha,paths) in enumerate(stream):
        paths=paths if len(paths)<=64 else []
        if step>=64 and len(paths)>=2 and count>=fence:
            prior=Counter(x for group in recent for x in group)
            for mode,rows in result.items():
                name=paths[select(sha,len(paths),mode)]
                anchor=ids.get(name,-1)
                history=list(histories.get(anchor,()))
                ranks=rankings(history,prior,len(ids),anchor)
                # The hidden targets only enter after the six rankings have been calculated.
                targets=[p for p in paths if p!=name]
                visible={ids[p] for p in targets if p in ids}
                results=[]
                for order in ranks:
                    hits=[r for r,x in enumerate(order,1) if x in visible]
                    results.append([len(hits),hits[0] if hits else 0])
                sizes=[len(g) for _,g in history]
                if len({m for m in sizes if m>1})<=1:
                    assert all(ranks[0]==ranks[j] for j in (1,5,6,7,8))
                rows.append(dict(step=step,sha=sha,prefix=count,anchor=name,id=anchor,
                                 pool=len(ids)-int(anchor>=0),history=[s for s,_ in history],
                                 sizes=sizes,targets=targets,visible=sorted(visible),
                                 ranks=ranks,graded=results))
        assigned=[ids.setdefault(p,len(ids)) for p in paths]
        for x in assigned:
            histories[x].append((step,assigned))
        recent.append(assigned)
        count+=int(len(paths)>=2)
    return dict(raw_queries=result,paths=list(ids))


def boot(differences):
    random=Random(63117)
    vals=sorted(fmean(random.choices(differences,k=len(differences))) for _ in range(10000))
    def quantile(p):
        loc=(len(vals)-1)*p
        i=int(loc)
        return vals[i]+(loc-i)*(vals[i+1]-vals[i])
    return [quantile(.025),quantile(.975)]


def group(rows):
    if not rows:
        return None
    cols={m:[] for m in METHODS}
    actions=Counter()
    for r in rows:
        targets=len(r["targets"])
        for m,(hits,first) in zip(METHODS,r["graded"],strict=True):
            cols[m].append((hits/targets,int(hits>0),1/first if first else 0))
        left,right=r["ranks"][:2]
        x,y=(v[0] for v in r["graded"][:2])
        actions.update(changed_rank=int(left!=right),changed_members=int(set(left)!=set(right)),
                       win=int(y>x),loss=int(y<x),tie=int(y==x),targets=targets,
                       unseen=targets-len(r["visible"]))
    return dict(n=len(rows),actions=dict(actions),methods={
        m:{k:fmean(s[j] for s in v) for j,k in enumerate(METRICS)} for m,v in cols.items()})


def summarize(repos,mode):
    rows={name:v["raw_queries"][mode] for name,v in repos.items()}
    project={name:group(v) for name,v in rows.items()}
    observed={n:v for n,v in project.items() if v}
    all_rows=[r for rr in rows.values() for r in rr]
    pooled=group(all_rows)
    if not pooled:
        return dict(projects=project,pooled=None)
    equal={m:{k:fmean(v["methods"][m][k] for v in observed.values())
              for k in METRICS} for m in METHODS}
    deltas={n:v["methods"]["size"]["recall"]-v["methods"]["anchor8"]["recall"]
            for n,v in observed.items()}
    extra={}
    for control in ("size","observation","square"):
        ds={n:v["methods"]["double"]["recall"]-v["methods"][control]["recall"]
            for n,v in observed.items()}
        extra[control]=dict(mean=fmean(ds.values()),projects=ds,bootstrap_project_95=boot(list(ds.values())))
    mixed=[r for r in all_rows if len({s for s in r["sizes"] if s>1})>=2]
    return dict(projects=project,pooled=pooled,project_means=equal,
                size_minus_count=dict(mean=fmean(deltas.values()),projects=deltas,
                                      bootstrap_project_95=boot(list(deltas.values()))),
                double_minus_control=extra,varied_sizes=group(mixed),constant_sizes=len(all_rows)-len(mixed))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh",action="store_true")
    parser.add_argument("--verify",action="store_true")
    a=parser.parse_args()
    assert sha256((HERE/"PROTOCOL_RU.md").read_bytes()).hexdigest()==PROTOCOL
    assert sha256((HERE/"ANCHOR_OBSERVATION_RU.md").read_bytes()).hexdigest()==EXTRA_PROTOCOL
    roots={"panel":R63/"panel"} if a.fresh else {n:R62/n for n in ("panel","confirmation","rank_panel")}
    repos={}
    sources={}
    for label,folder in roots.items():
        fp=folder/"events.json.gz"
        sources[label]=sha256(fp.read_bytes()).hexdigest()
        for repo,stream in read(fp).items():
            assert repo not in repos
            obj=play(stream)
            obj.update(panel=label,head=stream[-1][0])
            repos[repo]=obj
    summary={}
    for mode in ("B","alt"):
        summary[mode]={label:summarize({n:v for n,v in repos.items() if v["panel"]==label},mode)
                       for label in roots}
        summary[mode]["all"]=summarize(repos,mode)
    tag="fresh" if a.fresh else "development"
    for filename,obj in ((tag+"-rows.json.gz",dict(protocol=PROTOCOL,extra_protocol=EXTRA_PROTOCOL,method_order=METHODS,
                                                sources=sources,repositories=repos)),
                         (tag+"-results.json",summary)):
        if a.verify:
            assert read(HERE/filename)==json.loads(json.dumps(obj))
        else:
            write(HERE/filename,obj)
    print(tag,"B queries:",summary["B"]["all"]["pooled"]["n"],
          "macro Recall:",summary["B"]["all"]["project_means"])


if __name__=="__main__":
    main()
