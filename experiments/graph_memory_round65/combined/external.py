"""Replay both exposed sources before each possible next action of the disjoint SWE-agent runs."""
import argparse
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from hashlib import md5, sha256
import gzip
import json
from pathlib import Path
import sys
import time
from urllib.request import Request, urlopen

from policy import features, forecast, search_order

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
TRANSFER=ROUND/"transfer"
sys.path.insert(0,str(TRANSFER))
from predict import read, save, SEARCH
from acquire import editor, search_paths


def read_names(task):
    issue,actor,spec,source=task
    obj=spec["models"][actor]
    uri="https://swe-bench-submissions.s3.amazonaws.com/"+obj["key"]
    for attempt in range(3):
        try:
            with urlopen(Request(uri,headers={"User-Agent":"graph-memory-study/1"}),timeout=30) as reply:
                raw=reply.read(obj["size"]+1)
            break
        except OSError:
            if attempt==2:
                raise
            time.sleep(attempt+1)
    assert len(raw)==obj["size"] and md5(raw).hexdigest()==obj["etag"] and sha256(raw).hexdigest()==source["sha256"]
    steps=json.loads(raw)["trajectory"]
    projected=editor.project(raw,spec["repo"])[0]
    lookup={}
    counts=Counter()
    for step,old,expected in zip(steps,projected,source["events"],strict=True):
        if old[0] in SEARCH:
            names=search_paths(step,old[0],spec["repo"],counts)[:20]
            event=[old[0],[lookup.setdefault(p,len(lookup)) for p in names]]
        elif len(old)==3:
            event=["open" if old[0]=="open" else "window",lookup.setdefault(old[1],len(lookup))]
        else:
            event=["other"]
        assert event==expected
    return (issue,actor),{i:p for p,i in lookup.items()}


def build(cache, retain=False):
    rep=ROUND/"navigation/replication"
    roster=read(TRANSFER/"cohort.json")["tasks"]
    data=read(TRANSFER/"events.json.gz")
    args=[(r["issue"],r["actor"],roster[r["issue"]],r) for r in data]
    with ThreadPoolExecutor(max_workers=5) as pool:
        names=dict(pool.map(read_names,args))
    cats={c["base"]:c for row in read(rep/"catalogs.json.gz") for c in row.get("catalogs",[])}
    states={}
    with gzip.open(rep/"predictions.jsonl.gz","rt",encoding="utf-8") as file:
        for line in file:
            item=json.loads(line)
            states[item["issue"],item["actor"],item["source_step"]]=(features(item),item["anchor"],item["catalog_ok"])
    forecasts={}
    covered=set()
    for src in data:
        issue,actor=src["issue"],src["actor"]
        base=roster[issue]["base"]
        paths={}
        if base in cats:
            blob=(cache/(base+".paths.gz")).read_bytes()
            assert sha256(blob).hexdigest()==cats[base]["bytes_sha256"]
            paths={name:i for i,name in enumerate(json.loads(gzip.decompress(blob)))}
        labels=names[issue,actor]
        last,current_step=None,None
        recent=deque(maxlen=3)
        for i,event in enumerate(src["events"]):
            address=(issue,actor,current_step)
            if address in states:
                state,anchor,ready=states[address]
                if ready and labels[last] in paths:
                    assert paths[labels[last]]==anchor
                ordered=search_order(recent)
                proposal=[paths[labels[p]] for p in ordered if labels[p] in paths]
                forecasts[f"{issue}/{actor}/{i}"]=dict(source=current_step,issue=issue,actor=actor,repo=src["repo"],**forecast(state,proposal))
                covered.add(address)
            if event[0] in SEARCH:
                if last is not None and event[1]:
                    recent.append(event[1])
            elif event[0] in ("open","window") and event[1]!=last:
                current_step,last=i,event[1]
                if not retain:
                    recent.clear()
    assert covered==set(states)
    return forecasts


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cache",type=Path,default=Path("D:/CodexResearch/x20-r65-navigation/replication"))
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--retain",action="store_true")
    args=cli.parse_args()
    rows=build(args.cache,args.retain)
    file=HERE/("external-stale.json.gz" if args.retain else "external-predictions.json.gz")
    if args.verify:
        assert read(file)==rows
    else:
        save(file,rows)
    print("Predicted before",len(rows),"possible steps.",sha256(file.read_bytes()).hexdigest())
