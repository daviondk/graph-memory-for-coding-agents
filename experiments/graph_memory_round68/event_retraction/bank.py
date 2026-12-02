"""Recover original search receipts and compute an oracle from the complete, name-valued past."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import gzip
import hashlib
import itertools
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
R67=HERE.parents[1]/"graph_memory_round67"
sys.path.insert(0,str(R67/"unseen"))
from freeze import CACHE, SEARCH, read, retrieve


def compact(data):
    return json.dumps(data,ensure_ascii=True,separators=(",",":"),sort_keys=True).encode()


def store(file,obj,verify):
    raw=compact(obj)
    data=gzip.compress(raw,mtime=0) if file.suffix==".gz" else raw+b"\n"
    if verify:
        assert data==file.read_bytes(),file.name
    else:
        file.write_bytes(data)
    return dict(raw_bytes=len(raw),stored_bytes=len(data),sha256=hashlib.sha256(data).hexdigest())


def name_oracle(prefix,dropped,refill,base,rank,catalog,keep,imports):
    valid=(ev for ev in (prefix if refill else prefix[-3:]) if ev[0] not in dropped)
    kept=list(valid)[-3:]
    points=Counter()
    for _,names in reversed(kept):
        for p in names:
            points[p]+=Fraction(1,len(names))
    buffered=sorted(points,key=points.__getitem__,reverse=True)
    pair=[p for p in buffered if p in catalog and rank.get(p,0)>keep][:2]
    def shown(other):
        chosen=list(dict.fromkeys(pair+other))[:2]
        seq=itertools.chain(itertools.islice(base,keep),chosen,
                            (p for p in itertools.islice(base,keep,None) if p not in chosen))
        return [rank[p] for p in itertools.islice(seq,3)]
    return [[rank[p] for p in pair],shown([]),shown(imports)]


def replay(key,events,states,forecasts,aliases,tree):
    catalog=set(tree);cache={};past=[];fresh=[];current=None
    def path(i):
        return tree[i] if i<len(tree) else aliases[str(i)]
    upper=[];spare=[];reference=[]
    for step,ev in enumerate(events):
        if current is not None:
            current_step,baseline_f,baseline_s=forecasts[str(step)]
            assert current_step==source_step
            banks=[];extras=[];oracles=[]
            def encode(items):
                return [[i,len(paths),[rank[p] for p in paths if p in catalog and rank.get(p,0)>keep]] for i,paths in items]
            for prefix,given in ((fresh,baseline_f),(past,baseline_s)):
                active=prefix[-3:]
                assert all(i<step for i,_ in prefix)
                banks.append(encode(active));extras.append(encode(prefix[-6:-3]))
                stamp=source_step,tuple(i for i,_ in prefix[-6:])
                if stamp not in cache:
                    bymask=[]
                    for m in range(1<<len(active)):
                        ids={v[0] for j,v in enumerate(active) if m&(1<<j)}
                        static=name_oracle(prefix,ids,False,base,rank,catalog,keep,import_names)
                        full=name_oracle(prefix,ids,True,base,rank,catalog,keep,import_names)
                        bymask.append([static,full])
                    cache[stamp]=bymask
                oracle=cache[stamp]
                assert oracle[0][0][0]==oracle[0][1][0]==given
                oracles.append(oracle)
            upper.append([step,source_step,len(base),keep,imports,*banks])
            spare.append([step,*extras])
            reference.append([step,*oracles])
        kind=ev[0]
        if kind in SEARCH:
            if current is not None and ev[1]:
                past.append((step,ev[1]));fresh.append((step,ev[1]))
        elif len(ev)==3 and current!=ev[1]:
            current=ev[1];source_step=step;fresh=[]
            order,keep,imports,_,_=states[str(step)]
            base=tuple(path(i) for i in order)
            rank={p:i for i,p in enumerate(base,1)}
            assert len(rank)==len(base)
            import_names=[base[i-1] for i in imports]
    assert len(upper)==len(forecasts)
    return upper,spare,reference


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    prior=R67/"unseen"
    seal=read(prior/"prediction_seal.json")
    for f in ("states.json.gz","forecasts.json.gz","receipts.json.gz"):
        assert hashlib.sha256((prior/f).read_bytes()).hexdigest()==seal[f]
    roster=read(prior/"cohort.json")["tasks"];sources=read(prior/"receipts.json.gz")
    cats={c["base"]:c["bytes_sha256"] for rep in read(prior/"catalogs.json.gz") for c in rep["catalogs"]}
    aliases=read(R67/"demo/extra_paths.json.gz")
    states=read(prior/"states.json.gz");forecasts=read(prior/"forecasts.json.gz")
    jobs=[(q,a,t) for q,t in sorted(roster.items()) for a in sorted(t["models"])]
    trees={};bank={};spare={};oracle={}
    with ThreadPoolExecutor(8) as pool:
        for i,(q,a,events,receipt) in enumerate(pool.map(retrieve,jobs),1):
            key=q+"/"+a
            assert receipt["sha256"]==sources[key]["sha256"]
            sha=roster[q]["base"]
            if sha not in trees:
                blob=(CACHE/(sha+".paths.gz")).read_bytes()
                assert hashlib.sha256(blob).hexdigest()==cats[sha]
                trees[sha]=json.loads(gzip.decompress(blob))
            bank[key],spare[key],oracle[key]=replay(key,events,states[key],forecasts[key],aliases.get(key,{}),trees[sha])
            if i%30==0:
                print(i,"/",len(jobs),flush=True)
    summary={}
    for name,obj in (("bank.json.gz",bank),("spare.json.gz",spare),("oracle.json.gz",oracle)):
        summary[name]=store(HERE/name,obj,args.verify)
    summary.update(states=sum(len(v) for v in bank.values()),source_sha256=seal["receipts.json.gz"],
                   original_forecasts_sha256=seal["forecasts.json.gz"],trajectories=len(jobs))
    assert summary["states"]==2481
    store(HERE/"seal.json",summary,args.verify)
    print(summary)

if __name__=="__main__":
    main()
