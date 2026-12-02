"""Independent check of time ordering, output budgets, and factual outcomes from sealed path IDs."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
def read(directory,name):
    return json.loads(gzip.decompress((directory/name).read_bytes()))
def audit():
    early={i:gold for i,gold,k in read(HERE.parent/"retention","feedback.json.gz")}
    late={i:(gold,k) for i,gold,k in read(HERE,"feedback.json.gz")}
    arm=read(HERE,"predictions.json.gz")
    preds={r[1]:r for r in arm["rows"]}
    ledger=read(HERE,"ledger.json.gz");known=defaultdict(Counter);recent=defaultdict(dict)
    last=defaultdict(int);tested=Counter();hit=Counter();wins=losses=eligible=markers=0
    assert not set(early)&set(late)
    for repo,iid,phase,state in ledger["rows"]:
        pr=int(iid.rsplit("-",1)[1]);assert pr>last[repo];last[repo]=pr
        if state not in ("submitted","no-production","unsubmitted"):continue
        counts=known[repo]
        if phase=="late":
            gold,k=late[iid];row=preds[iid];_,_,_,pool,(f,t,a,m,c),cost=row
            assert k==sum(path in counts for path in gold)
            assert pool==len(counts)
            assert all(len(s)==len(set(s))==min(3,pool) and set(s)<=counts.keys() for s in (f,t,a,m,c))
            # The compact release has hashed names. Verify ordering up to unresolved
            # lexical ties independently, including support of the selected frequency prefix.
            strength=lambda p:(counts[p],recent[repo][p])
            assert [strength(p) for p in f]==sorted(map(strength,counts),reverse=True)[:3]
            new=[]
            for l in [f,t,f]:
                extra=[p for p in l if p not in new]
                if extra:new.append(extra[0])
            assert m==new
            assert (not c) or (c[0]==f[0])
            if len(c)>1:
                assert recent[repo][c[1]]==max(v for p,v in recent[repo].items() if p!=c[0])
            if len(c)>2:
                assert c[2]==next(p for p in f if p not in c[:2])
            full_n=sum(counts.values());two_n=sum(min(2,v) for v in counts.values())
            assert [z[0] for z in cost]==[0,two_n,full_n,two_n,0]
            markers+=sum(map(len,[f,t,a,m,c]));tested["late_forecasts"]+=1
            if gold:
                eligible+=1
                hits=[bool(set(s)&set(gold)) for s in [f,t,a,m,c]]
                hit.update(dict(zip(arm["arms"],map(int,hits))))
                wins+=hits[3] and not hits[0];losses+=hits[0] and not hits[3]
        else:
            gold=early[iid];tested["warm_readable"]+=1
        for p in gold:
            counts[p]+=1;recent[repo][p]=pr
    return dict(checks=dict(tested),primary_tasks=eligible,source_views_checked=markers,
                hit3=hit,primary_wins=wins,primary_losses=losses)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--verify",action="store_true");args=p.parse_args()
    res=audit();f=HERE/"audit.json";out=(json.dumps(res,indent=2,sort_keys=True)+"\n").encode()
    if args.verify:assert f.read_bytes()==out
    else:f.write_bytes(out)
    print(res)
