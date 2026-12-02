"""Generate candidate pools and history using only issue-side columns and exact pre-task Git objects."""
import argparse
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor,as_completed
from fractions import Fraction
from functools import lru_cache
import math
from pathlib import PurePosixPath
from cohort import HERE,digest,read,words,write
from history import acquire
from rank import build_row,similarity,votes

def anchor(mentions,paths,suffixes=(".py",)):
    known=set(paths);suffix=defaultdict(set)
    for p in paths:
        if p.endswith(suffixes):
            parts=p.split("/")
            for j in range(len(parts)):
                suffix["/".join(parts[j:])].add(p)
    for word in mentions:
        clean=word.replace("\\","/").strip("/")
        if clean in known:
            return clean
        parts=[s for s in clean.split("/") if s not in ("",".","..")]
        for j in range(len(parts)):
            matches=suffix.get("/".join(parts[j:]),())
            if len(matches)==1:
                return next(iter(matches))
    return None

@lru_cache(maxsize=24000)
def path_document(path):
    tokens=words(path)+2*words(PurePosixPath(path).name)
    return Counter(tokens)

def pool_of(catalog,query,changes):
    if not catalog:
        return []
    recency={}
    for age,(_,_,paths) in enumerate(changes):
        for p in paths:
            recency.setdefault(p,age)
    n=len(catalog);frequency=Counter();docs=[]
    for p in catalog:
        d=path_document(p);docs.append(d)
        frequency.update(d.keys())
    avg=sum(d.total() for d in docs)/n
    idf={w:math.log1p((n-v+0.5)/(v+0.5)) for w in set(query) if (v:=frequency[w])}
    def score(i):
        d=docs[i];norm=1.2*(0.25+0.75*d.total()/avg)
        s=sum(idf[t]*tf*2.2/(tf+norm) for t,tf in sorted(d.items()) if t in idf)
        p=catalog[i]
        return (-s,recency.get(p,10**9),p)
    return [catalog[i] for i in sorted(range(n),key=score)[:20]]

def variable_ranks(q,paths,a,events):
    indices=list(range(len(paths)));fixed={i for i in indices if paths[i]==a};mobile=[i for i in indices if i not in fixed]
    sig={i:similarity(a,paths[i]) if a else (0,0,0,0,0) for i in mobile}
    past={i:sum(i in ix for _,_,ix in events) for i in mobile}
    groups=defaultdict(list)
    for i in mobile:
        groups[sig[i]].append(i)
    placebo={}
    for group in groups.values():
        members=sorted(group,key=lambda i:(digest((q+"\0"+paths[i]).encode()),i))
        for i,j in zip(members,members[1:]+members[:1]):
            placebo[i]=past[j]
    vp= votes(sig,any);vh=votes(past,bool);vs=votes(placebo,bool)
    def sort_with(*channels):
        permutation=iter(sorted(mobile,key=lambda i:-sum((c[i] for c in channels),Fraction(1,9+i))))
        return [i if i in fixed else next(permutation) for i in indices]
    return dict(native=indices,path=sort_with(vp),history=sort_with(vh),path_history=sort_with(vp,vh),path_reassigned=sort_with(vp,vs))

def project(q,task,obj,suffixes=(".py",)):
    paths=pool_of(obj["catalog"],task["query_words"],obj["transitions"])
    a=anchor(task["mentions"],obj["catalog"],suffixes)
    events=[]
    if a:
        for sha,_,touched in obj["transitions"]:
            if 2<=len(touched)<=20 and a in touched:
                hit=set(touched)
                events.append([sha,len(touched),[j for j,p in enumerate(paths) if p in hit and p!=a]])
                if len(events)==8:
                    break
    orders=variable_ranks(q,paths,a,events)
    if len(paths)==20:
        official,_=build_row(q,dict(paths=paths,anchors=[a] if a else [],events=[events]))
        assert orders==official
    prefix=orders["path_history"][:5]
    for name in ("native","history","path","path_history"):
        orders["locked_"+name]=prefix+[i for i in orders[name] if i not in prefix]
    assert all(sorted(v)==list(range(len(paths))) for v in orders.values())
    assert orders["locked_path_history"]==orders["path_history"]
    return dict(repo=task["repo"],base=task["base"],paths=paths,anchor=a,events=events,orders=orders,
                catalog_size=len(obj["catalog"]),history_transitions=len(obj["transitions"]),mode=obj["mode"])

def main(verify):
    roster=read(HERE/"cohort.json.gz")
    snap=HERE/"snapshots.json.gz"
    if verify or snap.exists():
        objects=read(snap)
    else:
        objects={}
        with ThreadPoolExecutor(max_workers=4) as executor:
            jobs={executor.submit(acquire,t["repo"],t["base"]):q for q,t in roster.items()}
            for job in as_completed(jobs):
                q=jobs[job];objects[q]=job.result()
                print(q,objects[q]["mode"],len(objects[q]["catalog"]),flush=True)
        write(snap,objects)
    assert set(objects)==set(roster)
    ranks={q:project(q,t,objects[q]) for q,t in roster.items()}
    dst=HERE/"ranks.json.gz"
    if verify:
        assert read(dst)==ranks
    else:
        write(dst,ranks)
    inputs=["cohort.json.gz","PROTOCOL_RU.md","roster.json","exposure.json","history.py","forecast.py","cohort.py",
            "snapshots.json.gz","ranks.json.gz"]
    seal={n:digest((HERE/n).read_bytes()) for n in inputs}
    if verify:
        assert read(HERE/"seal.json")==seal
    else:
        write(HERE/"seal.json",seal)
    print("sealed",len(ranks),"with anchors",sum(bool(v["anchor"]) for v in ranks.values()),Counter(v["mode"] for v in ranks.values()))

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
