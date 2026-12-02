"""Freeze the same causal window recommendations under true, reassigned and past lengths."""
import argparse
from collections import Counter, defaultdict, deque
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0,str(BASE))
import predict as base

require = base.require
ARMS = ("OverlapSuffix","ShuffleMean","ShuffleOnce","PastLength","Window1","Window2","Window4","Window8","MRU")


def store(name,obj,verify):
    path = HERE/name
    data = (json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    if name.endswith(".gz"):
        data=gzip.compress(data,mtime=0)
    if verify:
        require(path.read_bytes()==data,name)
    else:
        with path.open("xb") as f:
            f.write(data)


def load(name):
    data=(HERE/name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith(".gz") else data)


def hashkey(prefix,sid,cut):
    return int.from_bytes(sha256(f"r83-{prefix}/{sid}/{cut}".encode()).digest(),"big")


def forecast_session(sid,blocks,parent_rows):
    # Project the public availability mask alone before assigning the offline schedule.
    confirmed={receipt[1] for _,_,rs in blocks for receipt in rs if receipt[1]}
    qs,rs=deque(maxlen=8),deque(maxlen=8)
    visible_head,previous={},defaultdict(list)
    clusters=defaultdict(list)
    rows=[]
    bank={item[0]:item for item in parent_rows}
    for cut,starts,receipts in blocks:
        qhead=qs[0][1][0] if qs else 0
        if starts:
            for start in starts:
                visible_head[start]=qhead
            wire=base.encode(qs,rs)
            q,r=base.decode(wire)
            order,primary,meta=base.propose(wire)
            n,nr,span,fresh=meta
            p=bank.pop(cut)
            require(p==[cut,starts,order[:3],primary,len(order),meta],"parent forecast")
            # A zero-length window is used only if there are no searches.
            fallback=order[0] if order else 0
            mru=r[0][1] if r else fallback
            heads=[mru]+[base.vote(q[:size]) if fresh else mru for size in range(1,n+1)]
            phase=3 if not r else min(2,sum(end>r[0][0] for end,_ in q))
            key=n,fresh,phase
            past=previous[key]
            index=hashkey("past",sid,cut)%len(past) if past else None
            previous_len=past[index] if past else min(2,n)
            require(heads[span]==primary[0] and heads[min(4,n)]==primary[2] and
                    heads[n]==primary[1] and mru==primary[5],"locked parent methods")
            if starts[0] in confirmed:
                i=len(rows)
                clusters[key].append(i)
                # cut, start, fill, mru, heads by length, stratum, actual length, past length,
                # past successes not required, history storage, single-shuffle donor length.
                rows.append([cut,starts[0],order[:3],mru,heads,list(key),span,previous_len,
                             len(past),sum(map(len,previous.values())),None])
            past.append(span)
        for end,start,payload in receipts:
            if start:
                rs.appendleft((end,payload,visible_head[start]))
            else:
                qs.appendleft((end,payload))
    require(not bank,"all previous forecasts")
    histogram=[]
    for key,idx in sorted(clusters.items()):
        counts=Counter(rows[i][6] for i in idx)
        target=sorted(idx,key=lambda i:(hashkey("order",sid,rows[i][0]),rows[i][0]))
        donor=sorted(idx,key=lambda i:(hashkey("donor",sid,rows[i][0]),rows[i][0]))
        for dst,src in zip(target,donor,strict=True):
            rows[dst][-1]=rows[src][6]
        require(Counter(rows[i][-1] for i in idx)==counts,"exact conditional histogram")
        histogram.append([list(key),[counts[n] for n in range(key[0]+1)]])
    return dict(rows=rows,strata=histogram,stored_past_lengths=sum(map(len,previous.values())))


def freeze(verify):
    original=base.get("seal.json")
    for f,h in original["files"].items():
        require(base.digest(BASE/f)==h,"parent seal")
    bank=base.get("inputs.json.gz")
    parent=base.get("forecasts.json.gz")
    data={sid:forecast_session(sid,blocks,parent[sid]) for sid,blocks in sorted(bank.items())}
    store("forecasts.json.gz",data,verify)
    files=("PROTOCOL_RU.md","forecast_control.py","forecasts.json.gz")
    store("seal.json",dict(files={f:base.digest(HERE/f) for f in files},
                           parent_seal=base.digest(BASE/"seal.json"),arms=ARMS,
                           wire_bytes=base.WIRE),verify)
    print("sealed first reads",sum(len(v["rows"]) for v in data.values()),"sessions",len(data))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    freeze(cli.parse_args().verify)

