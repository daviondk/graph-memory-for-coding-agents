"""Create predictions for every tool step, before applying that step to memory."""
import argparse
from collections import Counter, deque
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
OLD=HERE.parents[1]/"graph_memory_round61/search_memory"
SEARCH=("find_file","search_dir")
RULES=("recency","stale_first","fresh_first","immediate","last_fresh","fill","protect_one")


def read(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)


def save(path,data):
    b=(json.dumps(data,sort_keys=True,separators=(",",":"))+"\n").encode()
    path.write_bytes(gzip.compress(b,mtime=0) if path.suffix==".gz" else b)


def merge(*lists):
    return list(dict.fromkeys(x for items in lists for x in items))


def vote(lists, current):
    scores=Counter()
    for paths in reversed(lists):
        weight=Fraction(1,len(paths))
        for p in paths:
            if p!=current:
                scores[p]+=weight
    return sorted(scores,key=scores.__getitem__,reverse=True)


def policy(rec,old,new,immediate):
    return dict(recency=rec,stale_first=merge(old,rec),fresh_first=merge(new,rec),
                immediate=merge(immediate,rec),fill=merge(rec,new),
                protect_one=merge(rec[:1],new,rec[1:]))


def replay(events):
    seen={}
    current=None
    stale=deque(maxlen=3)
    fresh=deque(maxlen=3)
    immediate=[]
    forecasts=[]
    for event in events:
        rec=[p for p in reversed(seen) if p!=current]
        orders=policy(rec,vote(stale,current),vote(fresh,current),[p for p in immediate if p!=current])
        orders["last_fresh"]=merge([p for p in fresh[-1] if p!=current] if fresh else [],rec)
        forecasts.append(dict(orders=orders,current=current,fresh=len(fresh),distinct_seen=len(seen)))
        kind=event[0]
        immediate=[]
        if kind in SEARCH:
            items=list(dict.fromkeys(event[1]))[:20]
            immediate=items
            if items and current is not None:
                stale.append(items)
                fresh.append(items)
        elif kind in ("open","window"):
            target=event[1]
            if target!=current:
                fresh.clear()
            current=target
            seen.pop(target,None)
            seen[target]=True
    return forecasts


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    seal={}
    for tag,path in (("transfer",HERE/"events.json.gz"),("r61",OLD/"events.json.gz")):
        data=read(path)
        out=[dict(issue=r["issue"],actor=r["actor"],repo=r["repo"],forecasts=replay(r["events"]))
             for r in data if "events" in r]
        file=HERE/(tag+"-forecasts.json.gz")
        if args.verify:
            assert read(file)==out
        else:
            save(file,out)
        seal[tag]=dict(n=len(out),steps=sum(len(r["forecasts"]) for r in out),
                       input_sha256=sha256(path.read_bytes()).hexdigest(),
                       forecasts_sha256=sha256(file.read_bytes()).hexdigest())
    if args.verify:
        assert read(HERE/"seal.json")==seal
    else:
        save(HERE/"seal.json",seal)
    print(seal)


if __name__=="__main__":
    main()
