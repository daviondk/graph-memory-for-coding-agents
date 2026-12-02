"""Local, anonymous input projections and deterministic result serialization."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
R82=EXP/"graph_memory_round82"
CLAUDE={"Claude3":"next_read_external","Claude4":"next_read_replication"}
PANELS=("Cursor1","Cursor2","Claude3","Claude4")
WINDOWS=(4,2,8)


def load(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def save(path,data):
    raw=(json.dumps(data,sort_keys=True,separators=(",",":"))+"\n").encode()
    with path.open("xb") as file:
        file.write(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


def fingerprint(rows):
    return sha256(json.dumps(rows,separators=(",",":")).encode()).hexdigest()


def bank():
    cases,hashes={},{}
    def checked(folder,name,expected):
        path=folder/name
        token=sha256(path.read_bytes()).hexdigest()
        assert token==expected
        hashes[path.relative_to(EXP).as_posix()]=token
        return load(path)
    folder=R82/"replication"
    source=load(folder/"source.json")["files"]
    roster=checked(folder,"roster.json.gz",source["roster.json.gz"])
    events=checked(folder,"events.json.gz",source["events.json.gz"])
    assert events.keys()=={k for k,r in roster.items() if r["status"]=="included"}
    for k,r in sorted(roster.items()):
        if k not in events:
            continue
        panel="Cursor"+r["run"]
        rows=events[k]
        assert [i for i,_ in rows]==sorted({i for i,_ in rows})
        cases[panel+"/"+k]=(panel,r["task"],[tuple(paths) for _,paths in rows])
    for panel,name in CLAUDE.items():
        folder=EXP/"graph_memory_round71"/name
        source=load(folder/"source.json")["files"]
        data=checked(folder,"episodes.json.gz",source["episodes.json.gz"])
        for key,r in sorted(data.items()):
            searches=r["search"]
            ends=[row[1] for row in searches]
            assert ends==sorted(set(ends))
            cases[panel+"/"+key]=(panel,r["task"],[tuple(row[3]) for row in searches])
    assert all(paths and len(paths)==len(set(paths)) and all(type(p) is int and p>=0 for p in paths)
               for _,_,events in cases.values() for paths in events)
    return dict(sorted(cases.items())),hashes
