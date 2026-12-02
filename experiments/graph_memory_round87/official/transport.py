"""Apply a shared reversible encoder to the already frozen NRA and CountFloor schedules."""
from hashlib import sha256
from pathlib import Path
import numpy as np

from archive import Archive, Reader
from evaluate import read, store, R56, PRED, SOURCES

HERE=Path(__file__).resolve().parent


def deliver(archive, method, width):
    packets=archive.packets(method,width)
    header=next(packets)
    reader=Reader(archive.lengths,method,header)
    raw_seen, order_seen = {}, []
    decoded_seen = set()
    digest=sha256(header)
    counts=dict(total=len(header),ids=0,mode=0,aux=len(header),raw_rounds=0,dict_rounds=0)
    for d,baseline in enumerate(packets):
        n=sum(d<k for k in archive.lengths)
        ids=[int.from_bytes(baseline[i*width:(i+1)*width],"big") for i in range(n)]
        flags=1<<7
        tokens=bytearray()
        for i,f in enumerate(ids):
            if f in raw_seen:
                flags |= 1<<i
                tokens.append(raw_seen[f])
            else:
                tokens.extend(f.to_bytes(width,"big"))
                raw_seen[f]=len(raw_seen)
        raw=b"\0"+baseline[:n*width]
        alt=bytes([flags])+bytes(tokens)
        payload=alt if len(alt)<len(raw) else raw
        message=payload+baseline[n*width:]
        digest.update(message)
        counts["dict_rounds" if payload[0] else "raw_rounds"]+=1
        counts["ids"]+=len(payload)-1
        counts["mode"]+=1
        counts["aux"]+=len(message)-len(payload)
        counts["total"]+=len(message)
        restored=bytearray()
        cursor=1
        for i in range(n):
            if message[0] & (1<<i):
                f=order_seen[message[cursor]]
                cursor+=1
            else:
                f=int.from_bytes(message[cursor:cursor+width],"big")
                cursor+=width
            if f not in decoded_seen:
                order_seen.append(f)
                decoded_seen.add(f)
            restored.extend(f.to_bytes(width,"big"))
        restored.extend(message[cursor:])
        assert restored==baseline
        reader.advance(restored,width)
        found=reader.certified(5)
        if found is not None:
            break
    assert counts["total"]==counts["ids"]+counts["mode"]+counts["aux"]
    return counts|dict(digest=digest.hexdigest(),rounds=reader.d,entries=reader.entries),found


def run():
    primary=read(PRED)
    secondary=read(HERE/"count_items.json.gz")
    roster=read(R56/"roster.json")
    catalog=read(R56/"catalog.json.gz")
    ranks=read(R56/"publisher.json.gz")
    items={}
    projects=[]
    for q,r in sorted(roster.items()):
        if not r["eligible"]:
            continue
        projects.append(r["repo"])
        paths=catalog[r["base"]]
        ids={p:i for i,p in enumerate(paths)}
        arc=Archive([[ids[p] for p in ranks[q][s]] for s in SOURCES])
        items[q]={}
        for width in (primary[q]["width"],8):
            w=str(width)
            methods={}
            for m in ("nra","count_tail"):
                logs,answer=deliver(arc,m,width)
                source=(primary[q]["cost"][w] if m=="nra" else secondary[q][w])[m]
                assert logs["rounds"]==source["rounds"] and logs["entries"]==source["entries"]
                assert [paths[z] for z in answer]==primary[q]["ranking"][:5]
                methods[m]=logs
            items[q][w]=methods
    totals={}
    repos=sorted(set(projects))
    ix=[repos.index(r) for r in projects]
    draws=np.random.default_rng(870114).integers(len(repos),size=(10000,len(repos)))
    count=np.bincount(ix)[draws].sum(1)
    for w in ("2","8"):
        sums={m:{v:sum(row[w][m][v] for row in items.values())
                 for v in ("ids","mode","aux","total","raw_rounds","dict_rounds","entries","rounds")}
              for m in ("nra","count_tail")}
        delta=[row[w]["nra"]["total"]-row[w]["count_tail"]["total"] for row in items.values()]
        bs=np.bincount(ix,weights=delta)[draws].sum(1)/count
        totals[w]=dict(sums=sums,delta=dict(mean=float(np.mean(delta)),ci95=np.quantile(bs,[.025,.975]).tolist(),
                                            wins=sum(d>0 for d in delta),ties=sum(d==0 for d in delta),losses=sum(d<0 for d in delta)))
    return items,totals

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    items,results=run()
    store(HERE/"transport_items.json.gz",items,args.verify)
    store(HERE/"transport_results.json",results,args.verify)
    print(results)
