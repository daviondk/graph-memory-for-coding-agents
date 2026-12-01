"""Generate per-step forecasts from past observations, keeping future targets in a separate projection."""
import argparse
import gzip
import hashlib
import json
import sys
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen

from inventory import CACHE, EXP, HERE, NAV, digest, packed, read
COMBINED = EXP/"graph_memory_round65/combined"
TRANSFER = EXP/"graph_memory_round65/transfer"
sys.path.insert(0,str(COMBINED))
sys.path.insert(0,str(TRANSFER))
from acquire import editor, search_paths
from predict import SEARCH
from policy import features as insertion_features, forecast, search_order
from ranking import prepare, features as path_features


def retrieve(item):
    issue,actor,spec = item
    obj = spec["models"][actor]
    uri = "https://swe-bench-submissions.s3.amazonaws.com/"+obj["key"]
    err = None
    for attempt in range(3):
        try:
            with urlopen(Request(uri,headers={"User-Agent":"file-nav-research/1"}),timeout=30) as reply:
                raw = reply.read(obj["size"]+1)
            assert len(raw)==obj["size"] and hashlib.md5(raw).hexdigest()==obj["etag"]
            break
        except (OSError,ValueError,AssertionError) as exc:
            err=type(exc).__name__
            if attempt==2:
                return issue,actor,[],dict(error=err)
            time.sleep(attempt+1)
    events = []
    counts = Counter()
    for step,window in zip(json.loads(raw)["trajectory"],editor.project(raw,spec["repo"])[0],strict=True):
        kind = window[0]
        if kind in SEARCH:
            names = search_paths(step,kind,spec["repo"],counts)[:20]
            assert len(names)==len(set(names))
            events.append((kind,names))
        elif len(window)==3:
            _,anchor,lines = window
            output=step["observation"]
            header=editor.HEADER.search(output)
            pairs=[(int(m[1]),m[2]) for line in output[header.end():].splitlines() if (m:=editor.LINE.fullmatch(line))]
            assert [i for i,_ in pairs]==[v[0] for v in lines]
            body="\n".join(f"{n}\t{s}" for n,s in pairs)
            events.append((kind,anchor,body))
        else:
            events.append(("other",))
    return issue,actor,events,dict(sha256=digest(raw),size=len(raw),etag=obj["etag"],steps=len(events),
            valid_windows=sum(len(e)==3 for e in events))


def rollout(events, paths):
    catalog=set(paths)
    index={p:i for i,p in enumerate(paths)}
    table={p:path_features(p) for p in paths}
    history=[]
    current=None
    state=None
    fresh,stale=deque(maxlen=3),deque(maxlen=3)
    orders={}
    predictions={}
    observations=[]
    for step,event in enumerate(events):
        if state is not None:
            def proposal(queue):
                candidates=[index[p] for p in search_order(queue) if p in catalog]
                return forecast(state,candidates)
            a,b=proposal(fresh),proposal(stale)
            assert all(a[k]==b[k] for k in ("pool","keep","imports","fake"))
            predictions[step]=[current_step,a["search"],b["search"]]
        kind=event[0]
        if kind in SEARCH:
            if current is not None and event[1]:
                fresh.append(event[1])
                stale.append(event[1])
        elif len(event)==3:
            _,anchor,body=event
            if anchor==current:
                continue
            current=anchor
            current_step=step
            fresh.clear()
            aid=index.setdefault(anchor,len(index))
            table.setdefault(anchor,path_features(anchor))
            history.append(anchor)
            q=prepare(anchor,body,history,catalog,index,table)
            state=insertion_features(q)
            pos,protected,imports,fake=state
            order=list(pos)
            assert [pos[p] for p in order]==list(range(1,1+len(order)))
            assert order[:len(q["seen"])]==q["seen"] and all(p>protected for p in imports+fake)
            orders[step]=[order,protected,imports,fake,len(q["seen"])]
            observations.append([step,kind,aid])
    return orders,predictions,observations


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    roster=read(HERE/"cohort.json")["tasks"]
    catalog_meta={c["base"]:c for row in read(HERE/"catalogs.json.gz") for c in row.get("catalogs",[])}
    tasks=[(issue,actor,spec) for issue,spec in sorted(roster.items()) for actor in sorted(spec["models"])]
    states,forecasts,observed,receipts={},{},{},{}
    with ThreadPoolExecutor(8) as pool:
        for i,(issue,actor,events,receipt) in enumerate(pool.map(retrieve,tasks),1):
            task=roster[issue]
            base=task["base"]
            cat=catalog_meta.get(base)
            if cat:
                data=(CACHE/(base+".paths.gz")).read_bytes()
                assert digest(data)==cat["bytes_sha256"]
                paths=json.loads(gzip.decompress(data))
            else:
                paths=[]
            key=issue+"/"+actor
            states[key],forecasts[key],observed[key]=rollout(events,paths)
            receipts[key]=dict(repo=task["repo"],base=base,catalog_size=len(paths),catalog_ok=bool(cat),**receipt)
            if i%25==0:
                print(i,"/",len(tasks),"traces",flush=True)
    records={"states.json.gz":states,"forecasts.json.gz":forecasts,"receipts.json.gz":receipts}
    seal={"cohort_sha256":digest((HERE/"cohort.json").read_bytes()),
          "catalogs_sha256":digest((HERE/"catalogs.json.gz").read_bytes()),
          "protocol_sha256":digest((HERE/"PROTOCOL_RU.md").read_bytes()),
          "states":sum(map(len,states.values())),"forecasts":sum(map(len,forecasts.values())),
          "actors":len(tasks),"source_errors":sum("error" in r for r in receipts.values())}
    for path,record in [(HERE/n,d) for n,d in records.items()]+[(CACHE/"observed.json.gz",observed)]:
        blob=packed(record)
        seal[path.name]=digest(blob)
        if args.verify:
            assert path.read_bytes()==blob,path.name
        else:
            path.write_bytes(blob)
    path=HERE/"prediction_seal.json"
    if args.verify:
        assert read(path)==seal
    else:
        path.write_bytes((json.dumps(seal,sort_keys=True,indent=2)+"\n").encode())
    print(seal,flush=True)

if __name__=="__main__":
    main()
