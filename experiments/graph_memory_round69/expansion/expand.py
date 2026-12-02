"""Rank only issue-side candidates and immutable pre-task Git observations."""
import argparse
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor,as_completed
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import sys
from tasks import HERE,Q,EXT,read,write
sys.path.insert(0,str(Q))
from forecast import anchor,pool_of
from history import acquire

def merge(prefix,extra,base):
    return list(dict.fromkeys([*prefix,*extra,*base]))[:20]

def rank(task,snapshot):
    tree=snapshot["catalog"];history=snapshot["transitions"];known=set(tree)
    native=pool_of(tree,task["query_words"],history)
    resolved=list(dict.fromkeys(file for word in task["mentions"] if (file:=anchor([word],tree,EXT[task["language"]]))))
    head=native[:10];add=[p for p in resolved if p not in head][:5];prefix=head+add
    slots=min(5,min(20,len(tree))-len(prefix))
    selected=defaultdict(set)
    for a in resolved:
        used=0
        for age,(_,_,paths) in enumerate(history):
            if a in paths and 2<=len(paths)<=20:
                selected[age].add(a);used+=1
                if used==8:
                    break
    weights=defaultdict(Fraction);first={};evidence=[]
    for age,sources in sorted(selected.items()):
        sha,_,paths=history[age]
        evidence.append(dict(sha=sha,age=age,den=len(paths)-1,anchors=sorted(sources)))
        for p in paths:
            if p not in known or p in prefix or not (sources-{p}):
                continue
            weights[p]+=Fraction(1,len(paths)-1)
            first.setdefault(p,age)
    graph=sorted(weights,key=lambda p:(-weights[p],first[p],p))[:slots]
    recent=[]
    for _,_,paths in history:
        for p in sorted(paths):
            if p in known and p not in prefix and p not in recent and len(recent)<len(graph):
                recent.append(p)
        if len(recent)==len(graph):
            break
    assert len(recent)==len(graph)
    outputs=dict(native=native,direct=merge(prefix,[],native),graph=merge(prefix,graph,native),recent=merge(prefix,recent,native))
    assert all(len(o)==min(20,len(tree)) and len(set(o))==len(o) and o[:10]==head for o in outputs.values())
    assert all(r[:len(prefix)]==prefix for m,r in outputs.items() if m!="native")
    return dict(repo=task["repo"],base=task["base"],language=task["language"],mode=snapshot["mode"],catalog=len(tree),
                transitions=len(history),anchors=resolved,direct_insertions=add,graph_insertions=graph,recent_insertions=recent,
                evidence=evidence,top_graph_scores={p:[weights[p].numerator,weights[p].denominator,first[p]] for p in graph},orders=outputs)

def main(verify):
    roster=read(HERE/"cohort.json.gz");ref=read(HERE/"roster.json")["pins"]
    assert set(ref)==set(roster) and len(roster)==39 and len({r["repo"] for r in ref.values()})==36
    for q,r in roster.items():
        assert all(r[k]==v for k,v in ref[q].items())
    p=HERE/"snapshots.json.gz"
    if verify or p.exists():
        snap=read(p)
    else:
        snap={}
        with ThreadPoolExecutor(max_workers=4) as thread:
            jobs={thread.submit(acquire,r["repo"],r["base"]):q for q,r in roster.items()}
            for job in as_completed(jobs):
                q=jobs[job];snap[q]=job.result()
                print(q,snap[q]["mode"],len(snap[q]["catalog"]),flush=True)
        write(p,snap)
    assert set(snap)==set(roster)
    ranks={q:rank(r,snap[q]) for q,r in roster.items()}
    dst=HERE/"ranks.json.gz"
    if verify:
        assert ranks==read(dst)
    else:
        write(dst,ranks)
    files=("PROTOCOL_RU.md","roster.json","cohort.json.gz","tasks.py","expand.py","snapshots.json.gz","ranks.json.gz",
           "../quality/forecast.py","../quality/history.py","../quality/multi/select_tasks.py","../quality/cohort.py")
    seal={n:sha256((HERE/n).read_bytes()).hexdigest() for n in files}
    if verify:
        assert read(HERE/"seal.json")==seal
    else:
        write(HERE/"seal.json",seal)
    print("sealed",seal["ranks.json.gz"],Counter(r["mode"] for r in ranks.values()))

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
