"""Frozen address projections, including completed reads. No file contents or original queries are retained."""
from collections import Counter
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
R69=EXP/"graph_memory_round69"


def read(path):
    raw=Path(path).read_bytes()
    return json.loads(gzip.decompress(raw) if Path(path).suffix==".gz" else raw)


def save(path,data,verify=False):
    raw=(json.dumps(data,sort_keys=True,ensure_ascii=True,separators=(",",":"))+"\n").encode()
    if verify:
        assert json.loads(raw)==read(path),path
    else:
        path.write_bytes(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


def extract(verify):
    sys.path.insert(0,str(EXP/"graph_memory_round65/search"))
    from project import episodes_and_search
    mapping=Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context/evaluation_library.csv")
    folder=Path("D:/CodexResearch/x20-swe-context/traces")
    old=EXP/"graph_memory_round64/trace_read"
    assert sha256(mapping.read_bytes()).hexdigest()==read(old/"inputs.json")["mapping_sha256"]
    prior={r["session"]:r for r in read(old/"sequences.json.gz")}
    frozen=read(R69/"reachability/swe.json.gz")
    data={}
    c=Counter()
    for row in csv.DictReader(mapping.read_text("utf-8-sig").splitlines()):
        tid=row["trace_key"]
        sid=sha256(("trace-v1/"+tid).encode()).hexdigest()[:16]
        c["roster"]+=1
        if prior[sid].get("excluded"):
            continue
        raw=(folder/(tid+".jsonl")).read_bytes()
        assert sha256(raw).hexdigest()==prior[sid]["sha256"]
        c["eligible_sources"]+=1
        eps,_=episodes_and_search(raw)
        for i,(reads,searches) in enumerate(eps):
            key=f"{sid}/{i}"
            ids={}
            ev=[[t,len(paths),[ids.setdefault(p,len(ids)+1) for p in paths]] for t,_,paths in searches]
            assert ev==frozen[key]
            rs=[[start,end,ids.setdefault(path,len(ids)+1)] for start,path,end in reads]
            data[key]=dict(search=ev,reads=rs)
            c["searches"]+=len(ev)
            c["reads"]+=len(rs)
    assert set(data)==set(frozen)
    save(HERE/"episodes.json.gz",data,verify)
    save(HERE/"inputs.json",dict(c,episodes=len(data),old_bank_sha256=sha256((R69/"reachability/swe.json.gz").read_bytes()).hexdigest()),verify)
    print(c)


if __name__=="__main__":
    extract("--verify" in sys.argv)
