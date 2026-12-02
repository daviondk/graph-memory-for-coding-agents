"""Recover native reception times for the registered predictions without saving event bodies."""
import argparse
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
import requests

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
EXT=HERE.parent/"external"
R84=EXP/"graph_memory_round84/actions"
sys.path.insert(0,str(R84))
import extract_actions as july
sys.path.insert(0,str(EXP/"graph_memory_round85/transfer"))
import archive85 as archive
import prepare_transfer as transfer
from transfer_io import read, require


def ends(obj):
    lookup={}
    end={}
    for e in obj["events"]:
        if e["type"]=="tool_call" and e.get("tool")=="read":
            lookup[e["tool_call_id"]]=e["seq"]
        elif e["type"]=="tool_result" and e.get("tool_call_id") in lookup:
            end[lookup[e["tool_call_id"]]]=e["seq"]
    return end


def block_info(blocks,target,finished):
    rows=[]
    for cut,starts,received in blocks:
        if rows:
            rows[-1][1].extend([t,finished.get(t),bool(target[t])] for t in starts)
        for end,start,value in sorted(received):
            if start==0:
                rows.append([end,[]])
            else:
                require(finished[start]==end,"native successful receipt")
    return rows


def spring():
    cat=read(EXT/"catalog.json.gz")
    ledger=read(EXT/"ledger.json.gz")
    allowed=read(EXT/"inputs.json.gz")
    meta=cat["selected"]
    jobs=[]
    for i,sp in enumerate(cat["spring"]):
        wanted={rec["row"]:sid for sid,rec in meta.items() if sid in allowed and rec["shard"]==i}
        if wanted:
            jobs.append((sp,wanted))
    def process(job):
        found={}
        for sid,body in archive.selected(*job):
            require(sha256(body.encode()).hexdigest()==ledger[sid]["trajectory_sha256"],"previously admitted source hash")
            obj=json.loads(body)
            m=meta[sid]
            ident,rec,searches=transfer.behavior.archive.project(obj,str(m["run"]),{m["task"]:transfer.behavior.archive.anon("project",obj["repository"])})
            status,project=transfer.behavior.project(obj,sid,searches)
            require(sid==ident and status=="included","registered projection")
            blocks,target,_=project
            rows=block_info(blocks,{k:v[0] for k,v in target.items()},ends(obj))
            require([[a for a,b,ok in calls if ok] for end,calls in rows]==
                    [[a for a,q in calls] for words,calls in allowed[sid]],"same projected targets")
            found[sid]=rows
        return found
    out={}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for chunk in pool.map(process,jobs):
            out.update(chunk)
    require(set(out)==set(allowed),"spring coverage")
    return out


def july_cursor():
    old=july.archive.OBJECTS
    july.archive.OBJECTS=july.OBJECTS
    inputs=read(R84/"inputs.json.gz")
    labels=read(R84/"targets.json.gz")
    roster=read(R84/"roster.json.gz")
    held={s for s in inputs if sha256(("r83-provenance/"+roster[s]["project"]).encode()).digest()[0]>=128}
    out={}
    try:
        with requests.Session() as session:
            for run in ("3","4"):
                for obj in july.archive.slices(session,run):
                    sid=july.archive.anon("trace",obj["trajectory_id"])
                    if sid in held:
                        out[sid]=block_info(inputs[sid],dict(labels[sid]),ends(obj))
    finally:
        july.archive.OBJECTS=old
    require(set(out)==held,"July held-out coverage")
    return out


def claude():
    out={}
    for name in ("next_read_external","next_read_replication"):
        folder=EXP/"graph_memory_round71"/name
        p=folder/"episodes.json.gz"
        require(sha256(p.read_bytes()).hexdigest()==read(folder/"source.json")["files"][p.name],"Claude input hash")
        for sid,ep in read(p).items():
            if sha256(("r83-provenance/"+ep["project"]).encode()).digest()[0]<128:
                continue
            stamps=[end for _,end,_,files in ep["search"]]
            rows=[[t,[]] for t in stamps]
            for start,end,ok,q in ep["reads"]:
                i=bisect_left(stamps,start)-1
                if i>=0:
                    rows[i][1].append([start,end,bool(ok and end is not None and q is not None)])
            out[sid]=rows
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    require(__debug__,"run without -O")
    raw={}
    for fn in (claude,july_cursor,spring):
        data=fn()
        require(not(set(raw)&set(data)),"unique trace IDs")
        raw.update(data)
        print(fn.__name__,len(data),flush=True)
    path=HERE/"receipts.json.gz"
    if args.verify:
        require(read(path)==raw,"receipt verification")
    else:
        body=(json.dumps(raw,sort_keys=True,separators=(",",":"))+"\n").encode()
        with path.open("xb") as f:
            f.write(gzip.compress(body,mtime=0))
    print("Verified",len(raw),"frozen clock streams")


if __name__=="__main__":
    main()
