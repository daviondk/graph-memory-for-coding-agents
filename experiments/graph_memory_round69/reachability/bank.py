"""Project stable, episode-local file IDs from the existing frozen SWEContextBench and MiMo inputs."""
import argparse
from collections import Counter
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round65/search"))
from project import episodes_and_search


def read(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def save(path,data,verify):
    raw=(json.dumps(data,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        assert data==read(path),path
    else:
        path.write_bytes(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


def project(rows):
    by_name={}
    return [[ident,len(paths),[by_name.setdefault(p,len(by_name)+1) for p in paths]]
            for ident,paths in rows]


def swe():
    folder=Path("D:/CodexResearch/x20-swe-context/traces")
    mapping=Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context/evaluation_library.csv")
    expected=read(EXP/"graph_memory_round64/trace_read/inputs.json")
    assert sha256(mapping.read_bytes()).hexdigest()==expected["mapping_sha256"]
    prior={r["session"]:r for r in read(EXP/"graph_memory_round64/trace_read/sequences.json.gz")}
    out={}
    stats=Counter()
    for row in csv.DictReader(mapping.read_text("utf-8-sig").splitlines()):
        tid=row["trace_key"]
        sid=sha256(("trace-v1/"+tid).encode()).hexdigest()[:16]
        item=prior[sid]
        stats["roster"]+=1
        if item.get("excluded"):
            stats["excluded"]+=1
            continue
        data=(folder/(tid+".jsonl")).read_bytes()
        assert sha256(data).hexdigest()==item["sha256"]
        eps,_=episodes_and_search(data)
        stats["included"]+=1
        stats["verified_bytes"]+=len(data)
        for i,(_,events) in enumerate(eps):
            out[sid+"/"+str(i)]=project([(end,paths) for end,tool,paths in events])
    return out,dict(stats)


def mimo(path):
    original=read(path)
    out={}
    for trace in original:
        points=sorted((done,ps) for call,done,kind,ps in trace["events"] if kind=="list")
        out[trace["trace"]]=project(points)
    return out,dict(included=len(out),bank_sha256=sha256(path.read_bytes()).hexdigest())


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    base=EXP/"graph_memory_round68/transfer_plan/mimo/events.json.gz"
    phases={"swe":swe(),"mimo":mimo(base)}
    summaries={}
    for name,(records,meta) in phases.items():
        stats=dict(**meta,episodes=len(records),with_events=sum(bool(x) for x in records.values()),
                   events=sum(map(len,records.values())),max_events=max(map(len,records.values()),default=0))
        summaries[name]=stats
        save(HERE/(name+".json.gz"),records,args.verify)
    save(HERE/"inputs.json",summaries,args.verify)
    print(summaries)
