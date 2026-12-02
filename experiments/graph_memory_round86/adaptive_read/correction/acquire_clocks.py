"""Reconstruct complete native search completion and successful Read start/end clocks."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
import requests

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[2]
R84=EXP/"graph_memory_round84/actions"
R85=EXP/"graph_memory_round85"
EXT=EXP/"graph_memory_round86/external"
sys.path.insert(0,str(R84))
import extract_actions as july
sys.path.insert(0,str(R85/"transfer"))
import archive85 as archive
import prepare_transfer as transfer
from transfer_io import read, require


def project(blocks, transform):
    search=[]
    opens=[]
    for _,starts,receipts in blocks:
        for end,start,value in receipts:
            if start==0:
                search.append([end,[transform(v) for v in value]])
            else:
                opens.append([start,end,transform(value)])
    search.sort()
    opens.sort()
    require(len({t for t,row in search})==len(search) and len({s for s,e,v in opens})==len(opens),
            "unique physical source and call times")
    require(all(s<e for s,e,_ in opens),"native call/result timing")
    return [search,opens]


def failed_clock(obj,opens):
    completed={e.get("tool_call_id"):e["seq"] for e in obj["events"] if e["type"]=="tool_result"}
    accepted={start for start,end,file in opens}
    return [[e["seq"],completed.get(e.get("tool_call_id"))] for e in obj["events"]
            if e["type"]=="tool_call" and e.get("tool")=="read" and e["seq"] not in accepted]


def spring():
    panels={}
    wanted={}
    for folder in (R85/"transfer",R85/"hybrid",EXT):
        cat=read(folder/"catalog.json.gz")
        bank=read(folder/"inputs.json.gz")
        ledger=read(folder/"ledger.json.gz")
        if panels:
            require(panels["spring"]==cat["spring"],"same 37 pinned shards")
        panels=cat
        for sid,records in bank.items():
            meta=cat["selected"][sid]
            if meta["prior_project"]:
                continue
            require(sid not in wanted,"unique spring trace")
            wanted[sid]=(meta,ledger[sid],records)
    jobs=[]
    for i,sp in enumerate(panels["spring"]):
        rows={m["row"]:sid for sid,(m,_,_) in wanted.items() if m["shard"]==i}
        if rows:
            jobs.append((sp,rows))
    def process(job):
        found={}
        for sid,body in archive.selected(*job):
            m,lr,old=wanted[sid]
            require(sha256(body.encode()).hexdigest()==lr["trajectory_sha256"],"native trace digest for admitted SID")
            obj=json.loads(body)
            pid=transfer.behavior.archive.anon("project",obj["repository"])
            _,rec,searches=transfer.behavior.archive.project(obj,str(m["run"]),{m["task"]:pid})
            status,full=transfer.behavior.project(obj,sid,searches)
            require(status=="included","same admitted trace")
            blocks,target,counts=full
            transform=lambda code:int(sha256(f"r84/key/{sid}/{code}".encode()).hexdigest()[:13],16)
            sources,opens=project(blocks,transform)
            require([row for end,row in sources]==[row for row,calls in old],"same projected searches")
            indexed={start:v for start,end,v in opens}
            require(all(indexed[t]==v for row,calls in old for t,v in calls),"same projected Read addresses")
            require(len(opens)==lr["counts"].get("read_accepted",0),"all confirmed native Reads")
            found[sid]=[sources,opens,failed_clock(obj,opens)]
        return found
    out={}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for batch in pool.map(process,jobs):
            out.update(batch)
    require(set(out)==set(wanted),"same admitted spring sessions")
    return out


def july_cursor():
    old=july.archive.OBJECTS
    july.archive.OBJECTS=july.OBJECTS
    inputs=read(R84/"inputs.json.gz")
    roster=read(R84/"roster.json.gz")
    out={}
    try:
        with requests.Session() as session:
            for run in ("3","4"):
                for obj in july.archive.slices(session,run):
                    sid=july.archive.anon("trace",obj["trajectory_id"])
                    if sid not in inputs:
                        continue
                    m=roster[sid]
                    _,rec,searches=july.archive.project(obj,run,{m["task"]:m["project"]})
                    status,full=july.saved.project(obj,sid,searches)
                    require(status=="included" and full[0]==inputs[sid],"frozen July events from native author bytes")
                    sources,opens=project(full[0],lambda x:x)
                    out[sid]=[sources,opens,failed_clock(obj,opens)]
    finally:
        july.archive.OBJECTS=old
    require(set(out)==set(inputs),"complete approved July cohort")
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    require(__debug__,"run without -O")
    raw=july_cursor()
    print("July",len(raw),flush=True)
    other=spring()
    require(not(set(raw)&set(other)),"disjoint trace identifiers")
    raw.update(other)
    for name,value in (("native.json.gz",{sid:items[:2] for sid,items in raw.items()}),
                       ("other_starts.json.gz",{sid:items[2] for sid,items in raw.items()})):
        path=HERE/name
        if args.verify:
            require(read(path)==value,"re-extraction differs: "+name)
        else:
            body=(json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode()
            with path.open("xb") as f:
                f.write(gzip.compress(body,mtime=0))
    print("All",len(raw),"complete native streams",flush=True)


if __name__=="__main__":
    main()
