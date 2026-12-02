"""Read suffices only through a metered cursor, then validate each result against independent full scans."""
from collections import Counter
import sys
from reader import CONTRACTS,STRATEGIES,Messages,oracle,query,varint
from workload import HERE,R73,read,sha,store,every

FIELDS=("rows","addresses","width_lookups","width_bytes","tie_passes","tie_address_additions")
def aggregate(rows):
    out={}
    for c in CONTRACTS:
        out[c]={}
        for mode in STRATEGIES:
            vecs=[r["work"][c][mode] for r in rows]
            stats={k:sum(v[j] for v in vecs) for j,k in enumerate(FIELDS)}
            stats["early"]=sum(v[0]<r["h"] for v,r in zip(vecs,rows))
            stats["quality"]={k:sum(r["quality"][k] for r in rows) for k in (("hit1",) if c=="ordered1" else ("hit3",) if c=="set3" else ("hit3","rr3_sixths"))}
            out[c][mode]=stats
    return out

def run(verify):
    ledger={};res={};allrows=[];catalog_total=Counter()
    for panel,entries in every():
        catalog={};rows=[]
        for (q,j,i),(events,kind,target,official) in entries:
            history=tuple(row for _,row in events)
            data=Messages(history);exact=oracle(history)[:3]
            if official is not None:assert exact==official
            for source,row in events:
                k=(q,source)
                if k in catalog:assert catalog[k]==len(row)
                catalog[k]=len(row)
            works={};reply={}
            for c in CONTRACTS:
                expected=exact[:1] if c=="ordered1" else sorted(exact) if c=="set3" else exact
                timings={};fullreads=sum(map(len,history))
                for mode in STRATEGIES:
                    out,work=query(data.cursor(),c,mode)
                    assert out==expected,(panel,q,j,i,c,mode,out,expected)
                    assert work[1]==sum(map(len,history[len(history)-work[0]:]))
                    if mode!="width":assert work[2:4]==(0,0)
                    assert not work[4] or (work[0]==len(history) and work[5]==fullreads)
                    timings[mode]=work
                assert timings["width"][0]<=timings["universal"][0]<=timings["singleton"][0]<=timings["full"][0]
                works[c]=timings;reply[c]=expected
            rank=exact.index(target)+1 if target in exact else 0
            rows.append(dict(id=q,section=j,node=i,h=len(history),kind=kind,work=works,answer=reply,r=rank,
                quality=dict(hit1=int(rank==1),hit3=int(rank>0),rr3_sixths=6//rank if rank else 0)))
        totals=aggregate(rows);cat=dict(events=len(catalog),width_bytes=sum(len(varint(v)) for v in catalog.values()),
            entries_without_sharing=sum(len(e) for _,(e,*_) in entries),bytes_without_sharing=sum(sum(len(varint(len(rr))) for k,rr in e) for _,(e,*_) in entries),
            max_width=max(catalog.values(),default=0))
        res[panel]=dict(n=len(rows),tasks=len({r["id"] for r in rows}),empty=sum(not r["h"] for r in rows),totals=totals,
            by_kind={k:aggregate([r for r in rows if r["kind"]==k]) for k in ("read","edit")},
            kind_n=Counter(r["kind"] for r in rows),catalog=cat,archived_decay=panel.startswith("external/"))
        ledger[panel]=rows;allrows.extend(rows);catalog_total.update({k:v for k,v in cat.items() if k!="max_width"})
    assert len(allrows)==1811
    summary=dict(n=len(allrows),panels=res,totals=aggregate(allrows),catalog=catalog_total,
        matched_outputs=12*len(allrows),source_sha={f:sha(R73/f) for f in ("robust_external/predictions.json.gz","robust_external/per-action.json.gz","robust_read/predictions.json.gz","robust_read/per-action.json.gz")})
    store(HERE/"receipts.json.gz",ledger,verify);store(HERE/"results.json",summary,verify)
    print(summary["n"],summary["catalog"])
    for c,d in summary["totals"].items():print(c,{m:(v["rows"],v["addresses"],v["width_lookups"],v["early"],v["tie_passes"]) for m,v in d.items()})

if __name__=="__main__":run("--verify" in sys.argv)
