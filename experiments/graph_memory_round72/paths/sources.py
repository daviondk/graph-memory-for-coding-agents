"""Reconstruct only approved R71 search IDs, in RAM, from both pinned author archives."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import sys
import requests

HERE=Path(__file__).resolve().parent
R71=HERE.parent.parent/"graph_memory_round71"
sys.path.insert(0,str(R71/"next_read_external"))
import prepare as r3


def read(path):
    body=path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)


def recover():
    banks={}
    stats={}
    src=r3.extract
    original=r3.file_id
    archives=[r3.RUN2,r3.RUN3,tuple(read(R71/"next_read_replication"/"source.json")["archive"])]
    src.OBJECTS=[*src.OBJECTS[:2],*archives]
    with requests.Session() as session:
        for index,folder in ((3,"next_read_external"),(4,"next_read_replication")):
            directory=R71/folder
            receipt=read(directory/"source.json")
            assert src.REV==receipt["source"] and tuple(receipt["archive"])==src.OBJECTS[index]
            for name,digest in receipt["files"].items():
                assert hashlib.sha256((directory/name).read_bytes()).hexdigest()==digest
            episodes=read(directory/"episodes.json.gz")
            needed={s:e for s,e in episodes.items() if e["search"]}
            found={}
            rows=src.fetch(session,index)
            assert len(rows)==111
            for raw in rows:
                row=json.loads(raw)
                sid=src.anon("trace",row["trajectory_id"])
                if sid not in needed:
                    continue
                prior=needed[sid]
                approved={p for _,_,_,files in prior["search"] for p in files}
                mapping={}
                def observe(session_id,relative):
                    assert session_id==sid
                    k=original(sid,relative)
                    if k in approved:
                        assert mapping.setdefault(k,relative)==relative
                    return k
                try:
                    r3.file_id=observe
                    projection,_=r3.record(row,sid,prior)
                finally:
                    r3.file_id=original
                assert projection["search"]==prior["search"] and mapping.keys()==approved
                assert len(set(mapping.values()))==len(approved)
                history=[(len(files),[mapping[p].encode("utf-8") for p in files]) for _,_,_,files in prior["search"]]
                found[sid]=history
            assert needed.keys()==found.keys()
            banks[str(index)]=found
            stats[str(index)]=dict(archive_bytes=src.OBJECTS[index][0],archive_sha256=src.OBJECTS[index][1],
                release_rows=len(rows),eligible=len(episodes),active=len(found),matched_events=sum(len(es) for es in found.values()),
                matched_ids=sum(len({p for _,v in es for p in v}) for es in found.values()),
                matched_occurrences=sum(d for es in found.values() for d,_ in es))
    return banks,stats
