"""Cross the coordinate system of opaque IDs with an adaptive lossless dictionary layout."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
import zlib

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import measure
from formats import State,Journal,Reader,pack_dictionary,unsigned,restore,images
from measure import np,study


MASK=(1<<52)-1


def permute(x):
    # Every step is bijective on unsigned 52-bit integers (odd multipliers).
    x=(x+0x9E3779B97F4A7)&MASK
    x=((x^(x>>24))*0xBF58476D1CE4F)&MASK
    x=((x^(x>>21))*0x94D049BB13311)&MASK
    return (x^(x>>27))&MASK


def dictionary_deltas(words):
    prev=-1
    body=bytearray(unsigned(len(words)))
    for f in words:
        body.extend(unsigned(f-prev-1))
        prev=f
    return bytes(body)


def alternatives(base,n_dictionary,words):
    replacement=dictionary_deltas(words)
    blobs=list(base)
    for k in range(0,8,2):
        payload=base[k][1+n_dictionary:]
        body=replacement+payload
        blobs.append(bytes((8+k,))+body)
        blobs.append(bytes((9+k,))+zlib.compress(body,9))
    return blobs


def load_alt(blob):
    if blob[0]<8:
        return restore(blob,keep_log=False)[1]
    typ=blob[0]-8
    raw=zlib.decompress(blob[1:]) if typ%2 else blob[1:]
    parse=Reader(raw)
    prev=-1
    words=[]
    for _ in range(parse.integer()):
        prev+=parse.integer()+1
        words.append(prev)
    ordinary=bytes((typ-typ%2,))+pack_dictionary(words)+raw[parse.i:]
    return restore(ordinary,keep_log=False)[1]


def traces(sid,events,original,weights):
    searches,opens=events
    stat=[State(),State()]
    logs=[Journal(),Journal()]
    records=[]
    fp=sha256()
    if not searches:
        return records,fp.hexdigest()
    first=searches[0][0]
    accepted=sorted((e,s,f) for s,e,f in opens)
    next_receipt=0
    for i,(t,row) in enumerate(searches):
        arrived=[]
        while next_receipt<len(accepted) and accepted[next_receipt][0]<t:
            e,s,f=accepted[next_receipt]
            arrived.append((s,f))
            next_receipt+=1
        for cond in range(2):
            new_row=row if cond==0 else [permute(f) for f in row]
            new_reads=arrived if cond==0 else [(s,permute(f)) for s,f in arrived]
            measure.advance(stat[cond],logs[cond],new_reads,new_row,first)
        target=measure.rank(stat[0],weights)
        vals=[]
        for cond in range(2):
            s,j=stat[cond],logs[cond]
            words=sorted(s.files.keys()|s.reads.keys())
            base,n=images(first,s,j)
            if cond==0:
                assert t==original[i][0] and [len(b) for b in base]==original[i][7:]
            full=alternatives(base,n,words)
            sizes=[len(b) for b in full]
            top=target if cond==0 else [permute(f) for f in target]
            for b in full:
                fp.update(len(b).to_bytes(4,"big")+b)
                cold=load_alt(b)
                assert measure.same(cold,s) and measure.rank(cold,weights)==top
            vals.append(sizes)
        records.append([t,*vals])
    return records,fp.hexdigest()


def summarize(sids,logs,meta):
    variants={}
    for cond,name in enumerate(("native","permuted"),1):
        for adapt,n in ((False,"fixed52"),(True,"choice")):
            agg=Counter()
            rows=[]
            for sid in sids:
                sums=Counter()
                for r in logs[sid]:
                    sz=r[cond]
                    j=min((0,1,2,3,8,9,10,11) if adapt else range(4),key=sz.__getitem__)
                    s=min((4,5,6,7,12,13,14,15) if adapt else range(4,8),key=sz.__getitem__)
                    sums.update(journal=sz[j],state=sz[s],delta=sz[s]-sz[j],
                                journal_delta_dict=j>=8,state_delta_dict=s>=8,
                                state_smaller=sz[s]<sz[j],tie=sz[s]==sz[j],journal_smaller=sz[s]>sz[j])
                agg.update(sums)
                if logs[sid]:
                    rows.append((meta[sid]["project"],sums["delta"]/len(logs[sid])))
            groups=sorted({p for p,v in rows})
            ids=[groups.index(p) for p,v in rows]
            draw=np.random.default_rng(870418).integers(len(groups),size=(10000,len(groups)))
            vals=np.array([v for p,v in rows])
            boot=np.bincount(ids,weights=vals)[draw].sum(1)/np.bincount(ids)[draw].sum(1)
            variants[name+"/"+n]=dict(totals=agg,mean=float(vals.mean()),ci95=np.quantile(boot,[.025,.975]).tolist())
    return variants


def save(name,data,verify):
    path=HERE/name
    if verify:
        assert study.json_input(path)==data,path.name
    else:
        body=(json.dumps(data,sort_keys=True,separators=(",",":"))+"\n").encode()
        with path.open("xb") as f:
            f.write(gzip.compress(body,mtime=0) if path.suffix==".gz" else body)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    raw,meta,_=study.inputs()
    fits=study.json_input(HERE.parents[1]/"results.json")
    weights=np.array([fits["train"]["fits"]["Flat"]["weights"][f] for f in study.FLAT])
    orig=study.json_input(HERE.parent/"snapshots.json.gz")
    logs={}
    digests={}
    for sid,v in sorted(meta.items()):
        if v["panel"] in study.TEST:
            logs[sid],digests[sid]=traces(sid,raw[sid],orig[sid],weights)
    results={p:summarize([sid for sid in logs if meta[sid]["panel"]==p],logs,meta) for p in study.TEST}
    save("results.json",results,args.verify)
    save("lengths.json.gz",logs,args.verify)
    save("digests.json.gz",digests,args.verify)
    for panel,r in results.items():
        print(panel,{k:(v["totals"]["journal"],v["totals"]["state"],round(v["mean"],2)) for k,v in r.items()})


if __name__=="__main__":
    main()
