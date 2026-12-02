"""Independently verify BM25 from inverted postings, first-parent window, ranks and per-file outcomes."""
from collections import Counter,defaultdict
from fractions import Fraction
import argparse
from hashlib import sha256
import math
from cohort import HERE,read,words,write
from rank import similarity

def native(catalog,query,changes):
    if not catalog:
        return []
    vocabulary=set(query);lists=defaultdict(list);lengths=[]
    for i,p in enumerate(catalog):
        terms=words(p)+words(p.rsplit("/",1)[-1])*2
        lengths.append(len(terms))
        for t,n in Counter(terms).items():
            if t in vocabulary:
                lists[t].append((i,n))
    mean_length=sum(lengths)/len(lengths);contributions=[[] for _ in catalog]
    for t,posting in sorted(lists.items()):
        df=len(posting);idf=math.log1p((len(catalog)-df+0.5)/(df+0.5))
        for i,count in posting:
            norm=1.2*(0.25+0.75*lengths[i]/mean_length)
            contributions[i].append(idf*count*2.2/(count+norm))
    score=list(map(sum,contributions))
    ages={p:i for i,row in reversed(list(enumerate(changes))) for p in row[2]}
    return [catalog[i] for i in sorted(range(len(catalog)),key=lambda i:(-score[i],ages.get(catalog[i],10**9),catalog[i]))[:20]]

def resolved(names,catalog):
    for spelling in names:
        path=spelling.replace("\\","/").strip("/")
        if path in catalog:
            return path
        parts=[s for s in path.split("/") if s not in ("",".","..")]
        for n in range(len(parts),0,-1):
            suffix="/".join(parts[-n:])
            matches=[p for p in catalog if p==suffix or p.endswith("/"+suffix)]
            if len(matches)==1:
                return matches[0]
    return None

def main(verify):
    report={}
    for root in (HERE,HERE/"multi"):
        ranks=read(root/"ranks.json.gz");snap=read(root/"snapshots.json.gz");issues=read(root/"cohort.json.gz")
        labels=read(root/"labels.json.gz")["rows"];graded=read(root/"per-issue.json.gz");stats=Counter()
        for q,r in ranks.items():
            obj=snap[q];catalog=obj["catalog"];changes=obj["transitions"];task=issues[q]
            assert len(changes)<=64 and all(y[1]==z[0] for y,z in zip(changes,changes[1:]))
            if changes:
                assert changes[0][0]==r["base"]
            p=native(catalog,task["query_words"],changes)
            assert p==r["paths"]
            a=resolved(task["mentions"],catalog)
            assert r["anchor"]==a
            old=[(sha,names) for sha,_,names in changes if 2<=len(names)<=20 and a in names][:8]
            expected=[[sha,len(names),[i for i,path in enumerate(p) if path!=a and path in names]] for sha,names in old]
            assert expected==r["events"]
            mobile=[i for i,path in enumerate(p) if path!=a];pri={i:Fraction(1,9+i) for i in mobile}
            path={i:similarity(a,p[i]) if a else (0,0,0,0,0) for i in mobile}
            history={i:sum(p[i] in names for _,names in old) for i in mobile}
            weight={}
            for name in ("path","history"):
                vals=path if name=="path" else history
                weight[name]={i:Fraction(1,9+sum(v>vals[i] for v in vals.values())) if (any(vals[i]) if name=="path" else vals[i]>0) else 0 for i in vals}
            for name,channels in (("path",("path",)),("history",("history",)),("path_history",("path","history"))):
                mov=sorted(mobile,key=lambda i:(-pri[i]-sum(weight[ch][i] for ch in channels),i))
                actual=list(range(len(p)))
                for slot,v in zip(mobile,mov):
                    actual[slot]=v
                assert r["orders"][name]==actual
            gold=set(labels[q]["gold"])
            for name,order in r["orders"].items():
                assert sorted(order)==list(range(len(p)))
                if name.startswith("locked_"):
                    head=r["orders"]["path_history"][:5]
                    assert order==head+[v for v in r["orders"][name[7:]] if v not in set(head)]
                if gold:
                    ranking=[p[i] for i in order]
                    for k in (5,10,20):
                        assert len(gold.intersection(ranking[:k]))/len(gold)==graded[q]["scores"][name]["Recall@"+str(k)]
                        stats["recall_entries"]+=1
                stats["method_rows"]+=1
            stats["issues"]+=1;stats["old_parent_transitions"]+=len(changes)
            stats["catalog_entries"]+=len(catalog)
        report[root.name]=dict(stats)
    dst=HERE/"audit.json"
    if verify:
        assert read(dst)==report
    else:
        write(dst,report)
    print(report)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
