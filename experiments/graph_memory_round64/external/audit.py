"""Independently recompute the candidate cut, path and Git ranks, and every graded metric."""
import argparse
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from math import log,isclose
import re
from collect import HERE,read,write

DROP={"test","tests","spec","specs","src","lib","main","__init__","init"}


def words(raw):
    separated=re.sub("([a-z0-9])([A-Z])",r"\1 \2",raw)
    return re.findall("[a-z0-9]+",separated.lower())


def candidates(paths,query):
    docs={p:Counter(w for w in words(p) if len(w)>1) for p in paths}
    avg=sum(sum(d.values()) for d in docs.values())/len(docs)
    freq=Counter()
    for doc in docs.values(): freq.update(set(doc))
    totals={}
    for p,d in docs.items():
        contributions=[]
        for term in sorted(set(d).intersection(query)):
            idf=log(1+(len(paths)-freq[term]+.5)/(freq[term]+.5))
            tf=d[term]
            contributions.append(idf*tf*2.2/(tf+1.2*(.25+.75*sum(d.values())/avg)))
        totals[p]=sum(contributions)
    return sorted(totals,key=lambda p:(-totals[p],p))[:20],totals


def lookup(mentions,tree):
    out=set()
    for mention in mentions:
        parts=[p for p in mention.split("/") if p not in {"",".",".."}]
        if not parts: continue
        if mention in tree and "/" in mention:
            out.add(mention); continue
        candidates=[p for p in tree if "/" in p and (mention.endswith("/"+p) or "/".join(parts)==p)]
        if candidates:
            out.add(max(candidates,key=len));continue
        matches=[p for p in tree if p.rsplit("/",1)[-1]==parts[-1]]
        if len(matches)==1: out.update(matches)
    return out


def describe(p):
    *dirs,name=p.split("/")
    stem=name.rsplit(".",1)[0] if "." in name else name
    components=[tuple(s for s in words(c) if s not in DROP) for c in dirs]
    return tuple(s for s in words(stem) if s not in DROP),[c for c in components if c]


def dice(a,b):
    a=set(a); b=set(b)
    return Fraction(2*len(a&b),len(a)+len(b)) if a or b else Fraction(0)


def pref(a,b):
    for i,(l,r) in enumerate(zip(a,b)):
        if l!=r:return i
    return min(len(a),len(b))


def similarity(a,b):
    sa,da=describe(a);sb,db=describe(b)
    return (int(bool(sa) and sa==sb),dice(sa,sb),pref(da[::-1],db[::-1]),
            dice([s for c in da for s in c],[s for c in db for s in c]),pref(da,db))


def perm(q,paths,anchors,events):
    mobile=[i for i,f in enumerate(paths) if f not in anchors]
    path={i:max((similarity(a,paths[i]) for a in anchors),default=(0,0,0,0,0)) for i in mobile}
    past={i:0 for i in mobile}
    for a in anchors:
        window=[names for _,size,names in events if 2<=size<=20 and a in names][:8]
        for i in mobile:
            past[i]+=sum(paths[i] in touched for touched in window)
    surrogate={}
    for value in set(path.values()):
        pool=sorted((i for i in mobile if path[i]==value),
                    key=lambda i:(sha256((q+chr(0)+paths[i]).encode()).digest(),i))
        for i,j in zip(pool,pool[1:]+pool[:1]): surrogate[i]=past[j]
    policies={}
    for name in ("native","history","path","path_history","path_reassigned"):
        weights={}
        for i in mobile:
            vote=Fraction(1,9+i)
            if name in {"path","path_history","path_reassigned"} and any(path[i]):
                vote+=Fraction(1,9+sum(s>path[i] for s in path.values()))
            if name in {"history","path_history","path_reassigned"}:
                hist=surrogate if name=="path_reassigned" else past
                if hist[i]: vote+=Fraction(1,9+sum(s>hist[i] for s in hist.values()))
            weights[i]=vote
        repl=iter(sorted(mobile,key=lambda i:(-weights[i],i)))
        policies[name]=[next(repl) if i in mobile else i for i in range(len(paths))]
    return policies


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--article",action="store_true")
    args=parser.parse_args()
    prefix="article-" if args.article else ""
    selected=read("inventory.json.gz")["selected"]; source=read(prefix+"source.json.gz")["rows"]
    projected=read(prefix+"actor-inputs.json.gz"); ranks=read(prefix+"ranks.json.gz")
    labels=read(prefix+"labels.json.gz")["rows"]; grades=read(prefix+"graded.json.gz")
    counts=Counter()
    for q,r in source.items():
        paths,scored=candidates(r["tree"],selected[q]["terms"])
        assert paths==[p for p,v in projected[q]["pool"]],q
        assert all(isclose(v,scored[p],abs_tol=1e-12) for p,v in projected[q]["pool"])
        literal=lookup(selected[q]["mentions"],r["tree"])
        assert literal=={v[0] for v in projected[q]["anchor_matches"].values()},q
        counts["top20_and_anchor_checks"]+=1
        for scope in ("explicit","with_inferred"):
            anchors=literal or ({paths[0]} if scope=="with_inferred" and scored[paths[0]]>0 else set())
            reference=perm(q,paths,anchors,r["past"])
            assert ranks[q][scope]==reference,q
            counts["rank_lists"]+=len(reference)
            if q not in labels: continue
            for condition,rawgold in (("all_gold",set(labels[q])),("unmentioned_gold",set(labels[q])-literal)):
                if not rawgold: continue
                for m,order in reference.items():
                    ranked=[paths[i] for i in order]
                    gold=grades[q][condition][scope][m]
                    for k in (1,5,10,20):
                        assert gold[f"Recall@{k}"]==len(set(ranked[:k])&rawgold)/len(rawgold)
                    assert gold["Hit@5"]==bool(set(ranked[:5])&rawgold)
                    first=next((i+1 for i,p in enumerate(ranked) if p in rawgold),None)
                    assert gold["MRR@20"]==(1/first if first else 0)
                    counts["metric_cells"]+=6
    write(prefix+"audit.json",dict(counts),args.verify)
    print(dict(counts))


if __name__=="__main__":
    main()
