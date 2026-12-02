"""An exhaustive oracle ranks all masks from source receipts, independently of set covering."""
import argparse
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from run import HERE,DATA,FILES,K,WIDTH,read,save

def brute(events,k):
    endpoints={};shortest={};rank_maps={};ids=[r[0] for r in events]
    for mask in range(1<<len(events)):
        selected=tuple(i for bit,i in enumerate(ids) if mask&(1<<bit))
        weights={};priority={};last={}
        for ident,den,paths in events:
            if ident not in selected:
                continue
            assert len(paths)==len(set(paths)) and 0<len(paths)<=den
            for pos,p in enumerate(paths):
                weights[p]=weights.get(p,Fraction(0))+Fraction(1,den)
                priority[p]=(-ident,pos)
                last[p]=ident
        ordered=sorted(weights,key=lambda p:(-weights[p],priority[p]))
        rank_maps[selected]={p:i for i,p in enumerate(ordered,1)}
        for p in ordered[:k]:
            key=(p,last[p])
            endpoints[key]=min(endpoints.get(key,len(selected)),len(selected))
            shortest[p]=min(shortest.get(p,len(selected)),len(selected))
    return endpoints,shortest,rank_maps

def check_case(events,k,rows):
    endpoints,shortest,answers=brute(events,k)
    assert set(shortest)=={int(p) for p in rows}
    checked=Counter(masks=len(answers),reachable_pairs=len(shortest),feasible_latest_pairs=len(endpoints))
    for p,n in shortest.items():
        row=rows[str(p)]
        assert len(row["exact"])==n
        assert set(s["latest"] for s in row["by_latest"])=={i for x,i in endpoints if x==p}
        for m in ("exact","greedy","canonical"):
            ids=tuple(row[m])
            assert answers[ids][p]<=k
            checked["global_certificate_ranks"]+=1
        for s in row["by_latest"]:
            assert len(s["exact"])==endpoints[p,s["latest"]]
            for m in ("exact","greedy","canonical"):
                ids=tuple(s[m])
                assert len(set(ids))==len(ids) and tuple(sorted(ids))==ids and ids[-1]==s["latest"]
                assert all(p in files for i,_,files in events if i in ids)
                assert answers[ids][p]<=k
                checked["fixed_certificate_ranks"]+=1
    return checked

def synthetic(source,free_opt):
    x=read(HERE/source)
    events=x["events"];f=x["file"];k=x["k"];latest=x["fixed"]["latest"]
    fixed,free,orders=brute(events,k)
    assert fixed[f,latest]==3 and free[f]==free_opt
    exact=tuple(x["fixed"]["exact"]);greedy=tuple(x["fixed"]["greedy"])
    assert orders[exact][f]==orders[greedy][f]==3 and len(exact)==3 and len(greedy)==4
    assert len(x["global_free_latest"]["greedy"])==(2 if free_opt==2 else 4)
    return dict(masks=len(orders),fixed_latest=latest,fixed_minimum=fixed[f,latest],fixed_greedy=len(greedy),
                fixed_exact_rank=orders[exact][f],fixed_greedy_rank=orders[greedy][f],free_latest_minimum=free[f],
                free_latest_greedy=len(x["global_free_latest"]["greedy"]))

def main(verify):
    raw=read(HERE/"certificates.json.gz");stats=read(HERE/"results.json");pins=read(HERE/"inputs.json")
    out={}
    for corpus,file in FILES.items():
        p=DATA/(file+".json.gz");assert sha256(p.read_bytes()).hexdigest()==pins[corpus]["sha256"]
        bank=read(p);totals=Counter();observed=set()
        for ep,es in bank.items():
            for n in range(1,len(es)+1):
                key=f"{ep}|{n}";observed.add(key)
                totals.update(check_case(es[max(0,n-WIDTH):n],K,raw[corpus][key]))
        assert observed==set(raw[corpus])
        assert totals["reachable_pairs"]==stats[corpus]["counts"]["reachable_pairs"]
        out[corpus]=dict(totals)
    out["fixed_latest_counterexample"]=synthetic("counterexample.json",2)
    out["free_latest_counterexample"]=synthetic("free-latest-counterexample.json",3)
    save(HERE/"audit.json",out,verify)
    print(out)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
