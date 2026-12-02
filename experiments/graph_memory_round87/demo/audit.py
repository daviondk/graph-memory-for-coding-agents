"""Validate all SQLite top-fives against two independent full-history traversals."""
import argparse
from collections import Counter
from contextlib import closing
import gzip
import json
from pathlib import Path
import sys
import numpy as np
from engine import HERE, corpus, schedule, connect, ingest, query, actual, FEATURES

sys.path.insert(0, str(HERE.parent/"ranking"))
from model import encode, FLAT


def read(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix==".gz" else body)


def audit():
    data = corpus()
    assert tuple(FEATURES)==tuple(FLAT)
    weights = np.array([data["weights"][name] for name in FEATURES])
    cursor = read(HERE.parent/"ranking/tasks.json.gz")
    claude = read(HERE.parent/"cross_agent/tasks.json.gz")
    totals, guide = {}, {}
    for sid, s in sorted(data["sessions"].items()):
        counter = Counter(sessions=1)
        history = []
        stamps = [t for t,row in s["search"]]
        with closing(connect()) as db:
            for i,cut,row,reads in schedule(s):
                history.append(row)
                ingest(db,i,row,reads)
                visible = [f for start,end,f in s["opens"] if stamps[0]<start and end<cut]
                files, features, _, _ = encode(history,visible)
                sqlite_flat = query(db,i,"Flat")
                sqlite_search = query(db,i,"Search")
                assert [z["file"] for z in sqlite_search] == list(dict.fromkeys(f for r in reversed(history) for f in r))[:5]
                expected = np.argsort(-(features[:,:len(FLAT)] @ weights), kind="stable")[:5]
                assert [z["file"] for z in sqlite_flat] == [files[j] for j in expected], (sid,i)
                for z, j in zip(sqlite_flat,expected):
                    assert np.allclose(list(z["terms"].values()),features[j,:len(FLAT)]*weights,atol=1e-14,rtol=0)
                end = stamps[i+1] if i+1<len(stamps) else float("inf")
                target = next((f for start,_,f in s["opens"] if cut<start<end),None)
                assert actual(s,i)==target
                flat = [z["file"] for z in sqlite_flat]
                search = [z["file"] for z in sqlite_search]
                fr=flat.index(target)+1 if target in flat else 0
                sr=search.index(target)+1 if target in search else 0
                counter.update(searches=1,targets=int(target is not None),Flat=int(fr>0),Search=int(sr>0))
                if s["panel"]=="July4":
                    for label,valid in (("gained",0<fr<=3 and not sr),("lost",0<sr<=3 and not fr)):
                        if valid and label not in guide:
                            guide[label]=dict(session=sid,step=i+1,event=cut,actual=target,Flat=fr,Search=sr)
        if sid in cursor:
            ref=cursor[sid]
            for m in ("Flat","Search"):
                assert ref["arms"][m].get("hit",0)==counter[m]
            assert ref["counts"].get("targets",0)==counter["targets"]
        else:
            ref=claude[sid]
            for m in ("Flat","Search"):
                assert ref["methods"][m].get("hit",0)==counter[m]
            assert ref["targets"]==counter["targets"]
        totals.setdefault(s["panel"],Counter()).update(counter)
    assert set(guide)=={"gained","lost"}
    return dict(panels=totals,examples=guide)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect",action="store_true")
    args=cli.parse_args()
    p=HERE/"audit.json"
    values=audit()
    if args.collect:
        with p.open("x",encoding="utf-8",newline="\n") as f:
            f.write(json.dumps(values,sort_keys=True,indent=2)+"\n")
    assert read(p)==values
    print(values)
