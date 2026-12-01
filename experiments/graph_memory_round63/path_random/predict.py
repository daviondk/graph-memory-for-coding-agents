"""Freeze 999 x 287 top-five lists using only the original target-free data projection."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import gzip
import json
from math import lcm
from pathlib import Path
import random
import sys
import zlib

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"path_control"))
from rank import INPUT, INPUT_SHA, digest, read, similarity, write

PROTO="52966a43935f536ba5e574053eb02994d4c11405a4e8ef79af0ebad9c1751f65"
FIRST=63069001
LAST=63069999
SCALE=lcm(*range(9,29))


def compact(obj):
    return json.dumps(obj,separators=(",",":"),ensure_ascii=True).encode()


def create_queries(tasks):
    qs=[]
    blocks=defaultdict(list)
    for q,r in sorted(tasks.items()):
        paths=r["paths"]
        frozen={i for i,p in enumerate(paths) if p in r["anchors"]}
        mobile=sorted(set(range(20))-frozen)
        structural={i:max((similarity(a,paths[i]) for a in r["anchors"]),default=(0,)*5) for i in mobile}
        fixed={i:SCALE//(9+i)+(SCALE//(9+sum(s>structural[i] for s in structural.values())) if any(structural[i]) else 0)
               for i in mobile}
        raw=Counter(i for events in r["events"] for sha,size,indices in events for i in indices)
        history={i:SCALE//(9+sum(raw[j]>raw[i] for j in mobile)) if raw[i] else 0 for i in mobile}
        equivalent=defaultdict(list)
        for i,s in structural.items():
            equivalent[s].append(i)
        qpos=len(qs)
        changing=[]
        for members in equivalent.values():
            if len(members)<2 or len({history[i] for i in members})==1:
                continue
            members.sort(key=lambda i:paths[i])
            key=(r["repo"],tuple(paths[i] for i in members))
            blocks[key].append((qpos,tuple(members)))
            changing.extend(members)
        qs.append(dict(id=q,repo=r["repo"],frozen=frozen,mobile=mobile,fixed=fixed,history=history,changing=changing))
    return qs,blocks


def five(row,signal):
    mobile=sorted(row["mobile"],key=lambda i:(-row["fixed"][i]-signal[i],i))
    ranks=iter(mobile)
    return bytes(i if i in row["frozen"] else next(ranks) for i in range(5))


def make():
    allowed={INPUT.resolve(),(HERE/"PROTOCOL_RU.md").resolve()}
    accessed=set()
    active=[True]
    def guard(event,args):
        if active[0] and event=="open":
            f=Path(args[0]).resolve()
            if f not in allowed:
                raise RuntimeError(f"unregistered read: {f}")
            accessed.add(f)
    sys.addaudithook(guard)
    try:
        assert digest(INPUT)==INPUT_SHA and digest(HERE/"PROTOCOL_RU.md")==PROTO
        qs,blocks=create_queries(read(INPUT))
        truth=tuple(five(r,r["history"]) for r in qs)
        assert len(qs)==287
        repeated=sum(len(uses)>1 for uses in blocks.values())
        overlapping=0
        for repo,paths in blocks:
            current=set(paths)
            for repo2,other in blocks:
                if repo==repo2 and paths<other and current.intersection(other):
                    overlapping+=1
        meta=dict(tasks=[r["id"] for r in qs],initial=[list(x) for x in truth],
                  n_effective_block_keys=len(blocks),n_effective_block_instances=sum(map(len,blocks.values())),
                  n_synchronized_keys=repeated,
                  n_instances_of_synchronized_keys=sum(len(g) for g in blocks.values() if len(g)>1),
                  n_partially_overlapping_key_pairs=overlapping,
                  n_queries_with_variable_assignments=sum(bool(q["changing"]) for q in qs),
                  read_whitelist=sorted(p.name for p in accessed),seed_first=FIRST,seed_last=LAST)
        assert accessed==allowed
        blob=bytearray()
        for seed in range(FIRST,LAST+1):
            scores=[r["history"].copy() if r["changing"] else None for r in qs]
            for (repo,paths),uses in blocks.items():
                salt=sha256(compact([seed,repo,paths])).digest()
                indices=list(range(len(paths)))
                random.Random(int.from_bytes(salt,"big")).shuffle(indices)
                for qpos,members in uses:
                    source=qs[qpos]["history"]
                    for slot,permuted in enumerate(indices):
                        scores[qpos][members[slot]]=source[members[permuted]]
            blob.extend(b"".join(five(q,s) if s is not None else truth[i] for i,(q,s) in enumerate(zip(qs,scores))))
        assert len(blob)==999*287*5
        return bytes(blob),meta
    finally:
        active[0]=False


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    buf,meta=make()
    file=HERE/"predictions.bin.gz"
    packed=gzip.compress(buf,mtime=0)
    if args.verify:
        assert file.read_bytes()==packed and read(HERE/"manifest.json.gz")==meta
    else:
        file.write_bytes(packed)
        write(HERE/"manifest.json.gz",meta)
    seal={p:digest(HERE/p) for p in ("predict.py","PROTOCOL_RU.md","predictions.bin.gz","manifest.json.gz")}
    seal.update(inputs=INPUT_SHA,path_similarity_code=digest(HERE.parent/"path_control/rank.py"),
                payload="uint8 position 0..19; order by seed then query id then top-five position",
                raw_bytes=len(buf),stored_bytes=file.stat().st_size)
    if args.verify:
        assert read(HERE/"seal.json")==seal
    else:
        write(HERE/"seal.json",seal)
    print("Sealed",len(buf),"prediction coordinates;",meta["n_effective_block_keys"],"nonconstant keys.")
