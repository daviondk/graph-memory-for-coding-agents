"""Reconstruct scores, witness bits and byte counts directly from chronological Git path sets."""
import argparse
from collections import Counter,defaultdict,deque
from hashlib import sha256
import gzip
import json
from pathlib import Path
from statistics import fmean

HERE=Path(__file__).resolve().parent


def read(path):
    data=path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def gaps(ids):
    last=-1
    lengths=[]
    for f in sorted(ids):
        gap=f-last-1
        assert gap>=0
        lengths.append(max(1,(gap.bit_length()+6)//7))
        last=f
    return sum(lengths)


def raw_masks(blob):
    # Decode using positional arithmetic on the exact bytes stored in the observation.
    entries={}
    last=-1
    pos=0
    while pos<len(blob):
        gap=0
        factor=1
        while blob[pos]>=128:
            gap+=(blob[pos]-128)*factor
            pos+=1
            factor*=128
        gap+=blob[pos]*factor
        last+=gap+1
        entries[last]=blob[pos+1]
        assert entries[last]
        pos+=2
    return entries


def rewind(history,anchor):
    refs=[]
    masks=Counter()
    for age,(step,ids) in enumerate(reversed(history)):
        if len(ids)>1:
            refs.append(step)
        for f in ids:
            if f!=anchor:
                masks[f]+=2**(7-age)
    return refs,masks


def project(stream,evidence,slot_rows):
    fence=sum(2<=len(names)<=64 for _,names in stream)//2
    previous=0
    by_name={}
    last=defaultdict(lambda:deque(maxlen=8))
    recent=deque(maxlen=32)
    metric=defaultdict(list)
    reads=0
    for step,((sha,raw),left,right,reference) in enumerate(zip(stream,evidence["split_join"]["rows"],
                                                               evidence["signatures"]["rows"],slot_rows,strict=True)):
        paths=raw if len(raw)<=64 else []
        assert left["step"]==right["step"]==step
        should_ask=2<=len(paths)<=64 and step>=64 and previous>=fence
        assert ("ranks" in left)==("ranks" in right)==should_ask
        if should_ask:
            name=paths[int(sha,16)%len(paths)]
            anchor=by_name.get(name,-1)
            assert anchor==left["anchor"]==right["anchor"]
            history=last.get(anchor,[])
            refs,masks=rewind(history,anchor)
            assert raw_masks(bytes.fromhex(left["positive_mask"]))==masks
            assert left["positive_mask"]==right["positive_mask"]
            candidates=sorted(set(by_name.values())-{anchor})
            prior=Counter(f for ids in recent for f in ids)
            targets=[x for x in paths if x!=name]
            visible={by_name[x] for x in targets if x in by_name}
            for series in ("count","half"):
                weights=Counter()
                for age,(_,ids) in enumerate(reversed(history)):
                    for f in ids:
                        if f!=anchor:
                            weights[f]+=(1 if series=="count" else 128//(2**age))
                ordered=sorted(candidates,key=lambda f:(-weights[f],-prior[f],f))[:8]
                pairs=[[f,weights[f]] for f in ordered]
                assert pairs==left["ranks"][series]==right["ranks"][series]
                hits=[i for i,f in enumerate(ordered,1) if f in visible]
                metric[series].append((len(hits)/len(targets),int(bool(hits)),1/hits[0] if hits else 0))
            assert reference["rank"]==left["ranks"]["count"]
            filtered=[ids for _,ids in history if len(ids)>1]
            source=left["stats"]["source"]
            assert source.get("blob_bytes",0)==sum(gaps(ids) for ids in filtered)==reference["read"]["primary_bytes"]
            assert source.get("returned_integers",0)==len(filtered)
            assert source.get("ref_blob_input",0)==gaps(refs)
            expected_len=gaps(masks)+len(masks)
            assert left["stats"]["positive"]["blob_bytes"]==right["stats"]["source"]["blob_bytes"]==expected_len
            assert right["stats"]["positive"]["blob_bytes"]==expected_len
            assert left["stats"]["positive"].get("aggregate_blob_input",0)==source.get("blob_bytes",0)
            assert left["shared"]["prior_bytes"]==sum(gaps(ids) for ids in recent)==reference["read"]["prior_bytes"]
            reads+=1
        ids=sorted(by_name.setdefault(n,len(by_name)) for n in paths)
        sizes=Counter()
        for f in ids:
            old_refs,old_masks=rewind(last[f],f)
            last[f].append((step,ids))
            new_refs,new_masks=rewind(last[f],f)
            sizes.update(old_refs=gaps(old_refs),new_refs=gaps(new_refs),
                         old_masks=gaps(old_masks)+len(old_masks),new_masks=gaps(new_masks)+len(new_masks),
                         upserts=int(bool(new_refs)),deletes=int(bool(old_refs) and not new_refs))
        for row,field in ((left,"refs"),(right,"masks")):
            cost=row["write"]
            assert sizes["old_"+field]==cost.get("index_blob_read",0)
            assert sizes["new_"+field]==cost.get("index_blob_written",0)
            assert sizes["upserts"]==cost.get("upserts",0) and sizes["deletes"]==cost.get("deletes",0)
        recent.append(ids)
        previous+=int(len(paths)>=2)
    per_repo={m:[fmean(row[i] for row in values) for i in range(3)] for m,values in metric.items()}
    return dict(queries=reads,metrics=per_repo),metric


def finite():
    witnesses={}
    count=0
    for mask in range(256):
        slots=[(mask>>i)&1 for i in range(8)]
        assert sum(slots)==mask.bit_count()
        assert sum(hit*2**(7-age) for age,hit in enumerate(reversed(slots)))==mask
        signature=tuple(sum(slots[n:]) for n in range(9))
        assert signature not in witnesses
        witnesses[signature]=mask
        for bit in (0,1):
            after=slots[1:]+[bit]
            as_number=sum(v*(2**j) for j,v in enumerate(after))
            assert as_number==(mask>>1)|(bit<<7)
            count+=1
    return dict(histories=len(witnesses),one_bit_transitions=count,distinguishable_pairs=256*255//2)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    source=HERE.parent/"panel/events.json.gz"
    prior=HERE.parent/"slots/fresh-operations.json.gz"
    arc=HERE/"operations.json.gz"
    traces=read(source)
    raw=read(arc)
    old=read(prior)["runs"]
    assert set(raw)==set(traces)
    by_repo={}
    pooled=defaultdict(list)
    for repo,stream in traces.items():
        by_repo[repo],metrics=project(stream,raw[repo],old["fresh/"+repo]["split_join"]["rows"])
        for k,r in metrics.items():
            pooled[k].extend(r)
    total=sum(v["queries"] for v in by_repo.values())
    assert total==238
    report=dict(projects=by_repo,queries=total,ordered_scored_reads=4*total,
                distinct_rank_functions=2, transitions=2*sum(map(len,traces.values())),
                equal_projects={m:[fmean(v["metrics"][m][j] for v in by_repo.values()) for j in range(3)]
                                for m in pooled},
                pooled={m:[fmean(row[j] for row in obs) for j in range(3)] for m,obs in pooled.items()},
                metric_order=["recall@8","hit@8","mrr@8"],finite_witnesses=finite(),
                source=sha256(source.read_bytes()).hexdigest(),ledger=sha256(arc.read_bytes()).hexdigest(),
                previous_split_join=sha256(prior.read_bytes()).hexdigest())
    out=HERE/"audit.json"
    data=(json.dumps(report,indent=2,sort_keys=True)+"\n").encode()
    if args.verify:
        assert out.read_bytes()==data
    else:
        out.write_bytes(data)
    print(total,report["equal_projects"],report["pooled"])


if __name__=="__main__":
    main()
