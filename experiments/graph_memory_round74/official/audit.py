"""Replay official candidate eligibility using only sealed historical feedback IDs."""
from collections import Counter, defaultdict
from pathlib import Path
import argparse
import gzip
import json

HERE=Path(__file__).resolve().parent
def read(directory,filename):
    return json.loads(gzip.decompress((directory/filename).read_bytes()))
def run():
    early=read(HERE.parent/"retention","feedback.json.gz")
    later=read(HERE.parent/"holdout","feedback.json.gz")
    source={i:set(g) for i,g,_ in early+later};assert len(source)==len(early)+len(later)
    pred=read(HERE,"predictions.json.gz")["rows"];gold={v["id"]:set(v["gold"]) for v in read(HERE,"observed.json.gz")}
    hist=read(HERE,"history-ledger.json.gz")["rows"]
    repo_for={i:r for r,i,k in hist}
    byrepo=defaultdict(list)
    for i,paths in source.items():byrepo[repo_for[i]].append((int(i.rsplit("-",1)[1]),paths))
    targets={r["id"] for r in pred}
    assert targets==set(gold) and targets.isdisjoint(repo_for)
    matched=0;slots=0;hits=Counter();win=loss=0
    for v in pred:
        repo,i=v["repo"],v["id"];target_pr=int(i.rsplit("-",1)[1]);counts=Counter();last={}
        for pr,paths in byrepo[repo]:
            if pr>=target_pr:continue
            for key in paths:counts[key]+=1;last[key]=max(pr,last.get(key,0))
        assert set(counts)==set(v["pool"]);matched+=1
        ranks=v["arms"]
        for a,p in ranks.items():
            assert len(p)==len(set(p)) and set(p)<=set(counts)
            slots+=len(p);hits[a]+=bool(set(p)&gold[i])
        if v["status"]=="ok":
            f,t,r=ranks["frequency"],ranks["fifo2"],ranks["mix_recent"]
            strength=lambda p:(counts[p],last[p])
            assert [strength(p) for p in f]==sorted(map(strength,counts),reverse=True)[:3]
            if len(r)>1:assert last[r[1]]==max(value for path,value in last.items() if path!=r[0])
            quota=[]
            for arm in (f,t,f):
                eligible=[p for p in arm if p not in quota]
                if eligible:quota.append(eligible[0])
            assert ranks["mix_fifo"]==quota
            assert v["cost"]["mix_fifo"][0]==sum(min(2,n) for n in counts.values())
            assert v["cost"]["archive"][0]==sum(counts.values())
        mixed=bool(set(ranks["mix_fifo"])&gold[i]);freq=bool(set(ranks["frequency"])&gold[i])
        win+=mixed and not freq;loss+=freq and not mixed
    return dict(pools_exact=matched,addresses_checked=slots,historical_sources=len(source),
                official_ids_in_history=len(targets&set(repo_for)),hit3=hits,wins=win,losses=loss)
if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--verify",action="store_true");args=cli.parse_args()
    res=run();data=(json.dumps(res,sort_keys=True,indent=2)+"\n").encode();path=HERE/"audit.json"
    if args.verify:assert data==path.read_bytes()
    else:path.write_bytes(data)
    print(res)
