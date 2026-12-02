"""Independent candidate and score replay from the complete pinned directory and first-parent deltas."""
import argparse
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from expand import HERE,read,write
from audit import native,resolved

def ranks_from(task,snap):
    catalog=snap["catalog"];changes=snap["transitions"]
    native_order=native(catalog,task["query_words"],changes)
    mentioned=list(dict.fromkeys(x for term in task["mentions"] if (x:=resolved([term],catalog))))
    added=[p for p in mentioned if p not in native_order[:10]][:5];head=native_order[:10]+added
    supports={a:[j for j,(_,_,paths) in enumerate(changes) if 2<=len(paths)<=20 and a in paths][:8] for a in mentioned}
    events=sorted({j for js in supports.values() for j in js})
    known=set(catalog)
    paths={p for j in events for p in changes[j][2] if p in known and p not in head}
    scored=[]
    for p in paths:
        indices=[j for j in events if p in changes[j][2] and any(j in js and a!=p for a,js in supports.items())]
        if indices:
            score=sum((Fraction(1,len(changes[j][2])-1) for j in indices),Fraction())
            scored.append((-score,min(indices),p))
    graph=[p for _,_,p in sorted(scored)][:min(5,max(0,20-len(head)))]
    recent={}
    for j in reversed(range(len(changes))):
        for p in changes[j][2]:
            if p in known and p not in head:
                recent[p]=j
    recent=sorted(recent,key=lambda p:(recent[p],p))[:len(graph)]
    def finish(inserted):
        prefix=head+inserted
        return (prefix+[p for p in native_order if p not in set(prefix)])[:20]
    orders=dict(native=native_order,direct=finish([]),graph=finish(graph),recent=finish(recent))
    return mentioned,orders

def run(verify):
    rank=read(HERE/"ranks.json.gz");snap=read(HERE/"snapshots.json.gz");cohort=read(HERE/"cohort.json.gz")
    truth=read(HERE/"labels.json.gz")["rows"];graded=read(HERE/"per-issue.json.gz");summary=read(HERE/"results.json")
    total=Counter();acc=Counter()
    for q,r in rank.items():
        anchors,output=ranks_from(cohort[q],snap[q])
        assert anchors==r["anchors"] and output==r["orders"]
        total["catalog_file_instances"]+=len(snap[q]["catalog"])
        total["antecedent_changes"]+=len(snap[q]["transitions"])
        total["issues"]+=1
        for method,ordering in output.items():
            total["method_lists"]+=1
            g=set(truth[q]["gold"])
            if not g:
                continue
            ranked=[p for p in ordering if p in g]
            v={"Recall@20":len(g.intersection(ordering))/len(g),"Recall@15":len(g.intersection(ordering[:15]))/len(g),
               "Hit@20":int(bool(ranked)),"MRR@20":1/(1+ordering.index(ranked[0])) if ranked else 0}
            assert v==graded[q]["scores"][method]
            total["checked_metrics"]+=len(v)
            for k,value in v.items():
                acc[method,k]+=Fraction(value)
    for (m,k),v in acc.items():
        assert abs(float(v/len(graded))-summary["all"]["mean"][m][k])<1e-14
    artifact=HERE/"audit.json"
    if verify:
        assert read(artifact)==dict(total)
    else:
        write(artifact,dict(total))
    print(dict(total))

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");run(cli.parse_args().verify)
