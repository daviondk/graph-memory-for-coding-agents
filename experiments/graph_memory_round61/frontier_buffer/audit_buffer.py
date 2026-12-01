"""Independent byte reconstruction, activated-state checks and cross-panel comparisons."""
from collections import Counter, defaultdict, deque
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
sys.path.insert(0,str(HERE.parent/"frontier_proof"))
from check_frames import frame, inner_scoremap, varint
PANELS={"r60":"graph_memory_round60/panel","r59":"graph_memory_round59/holdout",
        "replication":"graph_memory_round57/replication","seed_pair":"graph_memory_round57/seed_pair"}
WIDTHS=(8,12,16,32)


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def explain(rows):
    names={}
    history=[]
    incidences=defaultdict(list)
    recent=deque(maxlen=32)
    cut=sum(2<=len(paths)<=64 for _,paths in rows)//2
    snapshots=[]
    ranks=hashlib.sha256()
    for t,(sha,paths) in enumerate(rows):
        if len(paths)>64:
            paths=[]
        if t>=64 and len(history)>=cut and len(paths)>=2:
            anchor=names.get(paths[int(sha,16)%len(paths)],-1)
            ids=incidences[anchor]
            scores=Counter(f for j in ids for f in history[j] if f!=anchor)
            tie=Counter(f for batch in recent for f in batch)
            best=sorted((f for f in names.values() if f!=anchor),key=lambda f:(-scores[f],-tie[f],f))[:8]
            ranks.update((json.dumps([(f,scores[f]) for f in best],separators=(",",":"))+"\n").encode())
            responses={}
            for w in WIDTHS:
                ordered=sorted(scores.values(),reverse=True)
                threshold=ordered[w-1] if len(ordered)>=w else 1
                chosen={f:s for f,s in scores.items() if s>=threshold}
                responses[w]=frame(0,inner_scoremap(chosen))
            price=(sum(len(varint(j)) for j in ids),sum(len(varint(f)) for j in ids for f in history[j]))
            snapshots.append((len(history),anchor,frame(4,varint(anchor+1)),responses,price))
        members=[names.setdefault(s,len(names)) for s in paths]
        recent.append(members)
        if len(members)>=2:
            for f in members:
                incidences[f].append(len(history))
            history.append(members)
    return snapshots,ranks.hexdigest()


def main():
    raw=read(HERE/"frames.json.gz")
    oracle={}
    for group,folder in PANELS.items():
        p=EXP/folder/"events.json.gz"
        assert hashlib.sha256(p.read_bytes()).hexdigest()==raw["sources"][group]
        for name,rows in read(p).items():
            oracle[group,name]=explain(rows)
    totals=json.loads((HERE/"results.json").read_bytes())
    all_checked=Counter()
    for key,c in raw["cases"].items():
        group,cap,method,width,name=key.split("/",4)
        checks,h=oracle[group,name]
        assert c["rank_sha"]==h
        tx,rx=hashlib.sha256(),hashlib.sha256()
        paid=0
        calls=0
        for row,(t,f,req,packets,sql) in zip(c["rows"],checks,strict=True):
            assert [t,f]==row[:2] and 0<=row[5]<=int(cap)
            if row[2].startswith("local"):
                assert len(row)==6 and row[3:5]==["",""]
            else:
                reply=packets[int(width)]
                assert req.hex()==row[3] and reply.hex()==row[4]
                assert (row[6].get("posting_bytes",0),row[6].get("body_bytes",0))==sql
                tx.update(req)
                rx.update(reply)
                calls+=1
                paid+=len(req)+len(reply)
            all_checked["read_positions"]+=1
        g=totals["/".join((group,cap,method,width))]["projects"][name]
        assert g["wire"]==paid and g["calls"]==calls
        assert tx.hexdigest()==c["tx_sha"] and rx.hexdigest()==c["rx_sha"]
        all_checked.update(rpc=calls,physical_replays=1)
    comparators={}
    for filename in ("results.json","transfer-results.json"):
        comparators.update(json.loads((HERE.parent/"frontier_cache"/filename).read_bytes()))
    table={}
    directions={}
    for group in PANELS:
        for cap in (1024,4096):
            key=f"{group}/{cap}"
            rows={}
            for method in ("known","scalar","lexicographic"):
                rows[method]=[totals[f"{key}/{method}/{w}"]["total"]["wire"] for w in WIDTHS]
            for ref in ("per_partner","full_map"):
                rows[ref+"_archived"]=comparators[f"{key}/{ref}"]["totals"]["wire"]
            table[key]=rows
            dirs={}
            for w in WIDTHS[1:]:
                v=totals[f"{key}/lexicographic/{w}"]
                costs=[p["delta_vs_8"] for p in v["projects"].values()]
                dirs[str(w)]={"project_wins":sum(x<0 for x in costs),"ties":sum(x==0 for x in costs),
                              "losses":sum(x>0 for x in costs),"total_delta":sum(costs)}
            directions[key]=dirs
    out=dict(checked=dict(all_checked),widths=WIDTHS,wire_by_panel_budget=table,
             lex_vs_width8=directions,frames_sha256=hashlib.sha256((HERE/"frames.json.gz").read_bytes()).hexdigest())
    # JSON round trip makes tuple/list type conventions explicit.
    out=json.loads(json.dumps(out))
    p=HERE/"audit.json"
    if "--verify" in sys.argv:
        assert json.loads(p.read_bytes())==out
    else:
        p.write_text(json.dumps(out,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(dict(all_checked))
    for label,rows in table.items():
        print(label,rows)


if __name__=="__main__":
    main()
