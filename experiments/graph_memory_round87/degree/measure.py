"""Audit the support-group archive on both previously sealed panels without relevance labels."""
import argparse
from collections import Counter
from fractions import Fraction
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import numpy as np

from index import admissible,check_layout,decode,encode


HERE=Path(__file__).resolve().parent
OFFICIAL=HERE.parent/"official"
TRANSFER=HERE.parent/"rank_transfer"
sys.path.insert(0,str(OFFICIAL))
from archive import Archive,exhaustive,server_query,replay
from transport import deliver
from evaluate import read,store,SOURCES,R56


def cases():
    codes=read(R56/"roster.json")
    catalog=read(R56/"catalog.json.gz")
    all_sources=read(R56/"publisher.json.gz")
    predictions=read(OFFICIAL/"predictions.json.gz")
    charges=read(OFFICIAL/"transport_items.json.gz")
    for key,meta in sorted(codes.items()):
        if not meta["eligible"]:
            continue
        paths=catalog[meta["base"]]
        ids={p:i for i,p in enumerate(paths)}
        assert paths==sorted(set(paths)) and len(paths)<=65536
        lists=[[ids[p] for p in all_sources[key][tag]] for tag in SOURCES]
        ref=[ids[p] for p in predictions[key]["ranking"][:5]]
        record=charges[key]["2"]["count_tail"]
        yield "Code2Test",key,meta["repo"],lists,ref,record["total"],record["rounds"],record["digest"]
    bank=read(TRANSFER/"inputs.json.gz")
    costs=read(TRANSFER/"receipts.json.gz")
    for key,r in sorted(bank.items()):
        assert r["catalog_size"]<=65536
        record=costs[key]["costs"]["2"]["CountFloor"]
        yield "Edit2Ripple",key,r["project"],r["lists"],costs[key]["ranking"][:5],record["bytes"],record["rounds"],record["digest"]


def count_stream(archive,dictionary):
    """Emit the complete sequence, including the normally unread tail, for storage accounting."""
    packets=iter(archive.packets("count_tail",2))
    yield next(packets)
    seen={}
    n=len(archive.lists)
    for packet in packets:
        if not dictionary:
            yield packet
            continue
        assert len(set(archive.lengths))==1
        ids=[int.from_bytes(packet[i*2:i*2+2],"big") for i in range(n)]
        flags=128
        alternate=bytearray()
        for i,f in enumerate(ids):
            if f in seen:
                flags|=1<<i
                alternate.append(seen[f])
            else:
                alternate.extend(f.to_bytes(2,"big"))
                seen[f]=len(seen)
        ref=bytes([flags])+alternate
        raw=b"\0"+packet[:2*n]
        yield (ref if len(ref)<len(raw) else raw)+packet[2*n:]


def measure(lists,panel,ref,baseline,rounds,count_digest):
    assert all(len(set(r))==len(r)==20 for r in lists)
    image=encode(lists)
    source=BytesIO(image)
    answer,m=decode(source,len(lists),20)
    prefix=image[:source.tell()]
    assert len(prefix)==m["bytes"] and len(prefix)<=len(image)
    assert answer==ref==exhaustive(lists)[:5]==server_query(lists,5)
    assert decode(BytesIO(prefix),len(lists),20)[0]==ref
    try:
        decode(BytesIO(prefix[:-1]),len(lists),20)
    except ValueError:
        pass
    else:
        raise AssertionError("truncation was accepted")
    # Validate that the archive can also return every candidate, including the unread groups.
    full_input=BytesIO(image)
    order,complete=decode(full_input,len(lists),20,k=sum(map(len,lists))+1)
    assert order==exhaustive(lists) and complete["positions"]==sum(map(len,lists))
    assert full_input.tell()==len(image)
    simple=b"".join(f.to_bytes(2,"big") for r in lists for f in r)
    sql_answer=b"".join(f.to_bytes(2,"big") for f in answer)
    old=Archive(lists)
    packed=list(count_stream(old,panel=="Code2Test"))
    cost_prefix=b"".join(packed[:rounds+1])
    assert len(cost_prefix)==baseline and sha256(cost_prefix).hexdigest()==count_digest
    if panel=="Code2Test":
        totals,old_answer=deliver(old,"count_tail",2)
        assert list(old_answer)==ref and totals["total"]==baseline
    else:
        timing=replay(old,"count_tail",2,5)
        assert timing["answer"]==ref and timing["bytes"]==baseline
    return dict(answer=answer,wire=m,full=complete,image_hex=image.hex(),
                transferred_sha256=sha256(prefix).hexdigest(),index_bytes=len(image),
                countfloor_wire=baseline,countfloor_entries=rounds*len(lists),raw_list_bytes=len(simple),
                full_countfloor_stream=sum(map(len,packed)),server_top5_bytes=len(sql_answer),
                source_and_index=len(simple)+len(image))


def summarize(rows):
    groups=sorted({r["project"] for r in rows})
    ids=[groups.index(r["project"]) for r in rows]
    draws=np.random.default_rng(870818).integers(len(groups),size=(10000,len(groups)))
    delta=np.array([r["wire"]["bytes"]-r["countfloor_wire"] for r in rows])
    means=np.bincount(ids,weights=delta)[draws].sum(1)/np.bincount(ids)[draws].sum(1)
    return dict(queries=len(rows),projects=len(groups),
        delta=dict(mean=float(delta.mean()),ci95=np.quantile(means,[.025,.975]).tolist(),
                   smaller=int((delta<0).sum()),equal=int((delta==0).sum()),larger=int((delta>0).sum())),
        wire={k:sum(r["wire"][k] for r in rows) for k in rows[0]["wire"]},
        full={k:sum(r["full"][k] for r in rows) for k in rows[0]["full"]},
        totals={k:sum(r[k] for r in rows) for k in ("index_bytes","countfloor_wire","countfloor_entries",
                   "raw_list_bytes","full_countfloor_stream","server_top5_bytes","source_and_index")},
        group_counts=dict(sorted(Counter(str(r["wire"]["groups"]) for r in rows).items())))


def check_counterexample():
    k=60
    assert admissible(4,20,k) and not admissible(2,100,k)
    # File 1 is unique at rank 1, file 999 is shared at rank 100 in two actual lists.
    synthetic=[[1,*range(2,100),999],[*range(200,299),999]]
    truth=Counter()
    for r in synthetic:
        assert len(r)==len(set(r))==100
        for pos,f in enumerate(r,1):
            truth[f]+=Fraction(1,k+pos)
    assert truth[1]==Fraction(1,61)>truth[999]==Fraction(2,160)
    try:
        encode(synthetic)
    except ValueError as ex:
        assert "intersect" in str(ex)
    else:
        raise AssertionError("counterexample should be refused")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("please run without -O")
    check_counterexample()
    data={"Code2Test":{},"Edit2Ripple":{}}
    for panel,q,project,lists,ref,base,rounds,digest in cases():
        record=measure(lists,panel,ref,base,rounds,digest)
        data[panel][q]={"project":project,**record}
    assert [len(rows) for rows in data.values()]==[105,54]
    results={p:summarize(list(bank.values())) for p,bank in data.items()}
    files=[R56/n for n in ("roster.json","publisher.json.gz","catalog.json.gz")]
    files.extend([OFFICIAL/"predictions.json.gz",OFFICIAL/"transport_items.json.gz",TRANSFER/"inputs.json.gz",TRANSFER/"receipts.json.gz"])
    hashes={p.relative_to(HERE.parents[1]).as_posix():sha256(p.read_bytes()).hexdigest() for p in files}
    store(HERE/"items.json.gz",data,args.verify)
    store(HERE/"results.json",dict(panels=results,inputs=hashes),args.verify)
    for p,r in results.items():
        print(p,r["wire"],r["totals"],r["delta"])


if __name__=="__main__":
    main()
