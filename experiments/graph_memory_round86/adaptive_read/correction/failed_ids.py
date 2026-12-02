"""Anonymize valid input addresses of other Spring4 Read calls for storage sensitivity."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import posixpath

from acquire_clocks import HERE,EXT,archive,transfer,read,require


def one(text,sid,meta,receipt,expected):
    require(sha256(text.encode()).hexdigest()==receipt["trajectory_sha256"],"accepted Spring4 source hash")
    obj=json.loads(text)
    addr={}
    files={}
    pending={}
    errors={}
    search=[]
    opens=[]
    behavior=transfer.behavior
    def old_id(path):
        value=addr.setdefault(path,len(addr)+1)
        return int(sha256(f"r84/key/{sid}/{value}".encode()).hexdigest()[:13],16)
    for e in obj["events"]:
        key=e.get("tool_call_id")
        if e["type"]=="tool_call" and e.get("tool") in ("read","grep"):
            args=e.get("input") or {}
            pending[key]=(e.get("tool"),e["seq"],args)
            if e.get("tool")=="read":
                errors[e["seq"]]=[None,"unclosed",behavior.absolute(args.get("path"))]
        if e["type"]!="tool_result" or key not in pending:
            continue
        tool,start,args=pending.pop(key)
        if tool=="read":
            status,path=behavior.opened(args,e)
            if path:
                ident=old_id(path)
                require(files.setdefault(ident,path)==path,"ID alias")
                opens.append([start,e["seq"],ident])
                del errors[start]
            else:
                errors[start]=[e["seq"],status,behavior.absolute(args.get("path"))]
        else:
            _,paths=behavior.archive.parse_result(e,args)
            if paths:
                row=[]
                for path in paths:
                    full=behavior.absolute(posixpath.join(*path.split("\0")))
                    require(full,"canonical search address")
                    ident=old_id(full)
                    require(files.setdefault(ident,full)==full,"ID alias")
                    row.append(ident)
                search.append([e["seq"],row])
    require([search,sorted(opens)]==expected,"entire accepted codebook and native ordering")
    extension=[]
    for start,(end,status,path) in sorted(errors.items()):
        ident=None
        if path is not None:
            if path in addr:
                ident=old_id(path)
            else:
                ident=int(sha256(("r86/rejected-read/"+sid+"/"+path).encode()).hexdigest()[:13],16)
            require(files.setdefault(ident,path)==path,"extended path collision")
        extension.append([start,end,status,ident])
    return sid,extension


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    require(__debug__,"run without -O")
    catalog=read(EXT/"catalog.json.gz")
    ledger=read(EXT/"ledger.json.gz")
    native=read(HERE/"native.json.gz")
    missing=read(HERE/"other_starts.json.gz")
    # Only sessions with unaccepted Read calls need to be fetched again.
    selected={sid:v for sid,v in catalog["selected"].items() if missing[sid]}
    jobs=[]
    for i,sp in enumerate(catalog["spring"]):
        wanted={m["row"]:sid for sid,m in selected.items() if m["shard"]==i}
        if wanted:
            jobs.append((sp,wanted))
    def process(job):
        return [one(text,sid,selected[sid],ledger[sid],native[sid])
                for sid,text in archive.selected(*job)]
    result={sid:[] for sid in catalog["selected"]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for chunk in pool.map(process,jobs):
            for sid,arr in chunk:
                require([v[:2] for v in arr]==missing[sid],"complete other starts")
                result[sid]=arr
    f=HERE/"failed_start_ids.json.gz"
    if args.verify:
        require(read(f)==result,"extended opaque IDs")
    else:
        body=(json.dumps(result,sort_keys=True,separators=(",",":"))+"\n").encode()
        with f.open("xb") as h:
            h.write(gzip.compress(body,mtime=0))
    print(len(result),"sessions,",sum(map(len,result.values())),"other Read starts")


if __name__=="__main__":
    main()
