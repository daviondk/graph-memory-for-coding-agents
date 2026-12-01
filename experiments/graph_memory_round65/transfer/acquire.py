"""Download pinned public objects into memory and retain only anonymous navigation events."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import md5, sha256
import importlib.util
import gzip
import json
from pathlib import Path
import sys
import time
from urllib.request import Request, urlopen

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
R61=EXP/"graph_memory_round61/search_memory"
sys.path.insert(0,str(R61))
from common import SEARCH, read
from project import search_paths


def load_parser():
    p=EXP/"graph_memory_round57/agent_trace/extract.py"
    spec=importlib.util.spec_from_file_location("editor_observations",p)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor=load_parser()


def project(task):
    issue,model,repo,obj=task
    uri="https://swe-bench-submissions.s3.amazonaws.com/"+obj["key"]
    last=""
    for attempt in range(3):
        try:
            with urlopen(Request(uri,headers={"User-Agent":"graph-memory-research/1"}),timeout=30) as reply:
                raw=reply.read(obj["size"]+1)
            assert len(raw)==obj["size"] and md5(raw).hexdigest()==obj["etag"]
            break
        except Exception as exc:
            last=type(exc).__name__+": "+str(exc)
            time.sleep(0.5*(attempt+1))
    else:
        return dict(issue=issue,actor=model,repo=repo,unavailable=last[:160])
    source=editor.project(raw,repo)[0]
    lookup={}
    counts=Counter()
    def key(p):
        return lookup.setdefault(p,len(lookup))
    events=[]
    for step,old in zip(json.loads(raw)["trajectory"],source,strict=True):
        kind=old[0]
        if kind in SEARCH:
            events.append([kind,[key(p) for p in search_paths(step,kind,repo,counts)[:20]]])
        elif len(old)==3:
            events.append(["open" if kind=="open" else "window",key(old[1])])
        else:
            events.append(["other"])
    return dict(issue=issue,actor=model,repo=repo,sha256=sha256(raw).hexdigest(),events=events)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    cohort=read(HERE/"cohort.json")
    tasks=[(issue,m,x["repo"],obj) for issue,x in sorted(cohort["tasks"].items()) for m,obj in sorted(x["models"].items())]
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows=list(pool.map(project,tasks))
    f=HERE/"events.json.gz"
    if args.verify:
        assert read(f)==rows
    else:
        b=json.dumps(rows,separators=(",",":"),sort_keys=True).encode()
        f.write_bytes(gzip.compress(b,mtime=0))
    print(len(rows),sum("events" in r for r in rows),"traces",f.stat().st_size,"bytes")


if __name__=="__main__":
    main()
