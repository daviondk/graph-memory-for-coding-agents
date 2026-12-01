"""Stream pinned public artifacts into ordered, session-local opaque address IDs."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import md5, sha256
import json
from pathlib import Path, PurePosixPath
import re
import sys
from time import sleep
from urllib.request import Request, urlopen

from bind import HERE, EXP, LIMIT, S3, digest, read, encode

sys.path.insert(0,str(EXP/"graph_memory_round57/agent_trace"))
from extract import HEADER, classify
from project import search_paths
from common import SEARCH

LOCK = "29c48baaa0148385478963a1890e6983b34a17c297755bd131670d1f17a6cd8f"
LINE_NO = re.compile(r"^(\d+):")
ACTS = {"open","goto","scroll_down","scroll_up"}


def project(raw, issue, actor, repo):
    ids, counts, events = {}, Counter(), []
    for step in json.loads(raw)["trajectory"]:
        kind = classify((step.get("action") or "").strip())
        event = ["other"]
        if kind in SEARCH:
            names = search_paths(step,kind,repo,counts)
            event = [kind,[ids.setdefault(p,len(ids)) for p in names]]
        elif kind in ACTS:
            observation = step.get("observation") or ""
            h = HEADER.search(observation)
            if h:
                path = PurePosixPath(h[1])
                if len(path.parts)>=3 and path.parts[0]=="/" and path.parts[1] in ("testbed",repo.replace("/","__")) and ".." not in path.parts:
                    # Only line numbers are interpreted. No code bytes or hashes are retained.
                    nums = [int(m[1]) for line in observation[h.end():].splitlines() if (m:=LINE_NO.match(line))]
                    if nums and all(a+1==b for a,b in zip(nums,nums[1:])):
                        p = str(PurePosixPath(*path.parts[2:]))
                        event = ["open" if kind=="open" else "window",ids.setdefault(p,len(ids))]
        events.append(event)
    return dict(issue=issue, actor=actor, repo=repo, events=events), counts


def fetch(args):
    issue,actor,repo,record = args
    for attempt in range(3):
        try:
            req = Request(S3+record["key"], headers={"If-Match":'"'+record["etag"]+'"'})
            with urlopen(req, timeout=30) as resp:
                assert resp.headers["ETag"].strip('"') == record["etag"]
                raw = resp.read(LIMIT+1)
            assert len(raw) == record["bytes"] and md5(raw).hexdigest() == record["etag"]
            t,stats = project(raw,issue,actor,repo)
            return t, dict(issue=issue, actor=actor, sha256=sha256(raw).hexdigest(), bytes=len(raw), counts=dict(stats))
        except OSError as err:
            if attempt==2:
                return None, dict(issue=issue,actor=actor,unavailable=type(err).__name__)
            sleep(attempt+1)


def crosscheck(cache):
    archive = EXP/"graph_memory_round57/agent_trace/sources.json"
    hashes = {(x["issue"],x["actor"]):x["sha256"] for x in read(archive)["sources"]}
    old = read(HERE.parent/"search_memory/events.json.gz")
    for t in old:
        raw = (cache/t["actor"]/(t["issue"]+".json")).read_bytes()
        assert sha256(raw).hexdigest() == hashes[t["issue"],t["actor"]]
        reduced,_ = project(raw,t["issue"],t["actor"],t["repo"])
        assert reduced==t
    print("Source parser agrees for",len(old),"archived traces.")


if __name__=="__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify",action="store_true")
    ap.add_argument("--crosscheck-r57",type=Path)
    opt = ap.parse_args()
    if opt.crosscheck_r57 is not None:
        crosscheck(opt.crosscheck_r57)
    else:
        assert digest(HERE/"cohort.json")==LOCK
        groups = read(HERE/"cohort.json")["tasks"]
        roster = [(issue,actor,spec["repo"],rec) for issue,spec in sorted(groups.items()) for actor,rec in sorted(spec["traces"].items())]
        traces,sources = [],[]
        with ThreadPoolExecutor(max_workers=5) as pool:
            for t,meta in pool.map(fetch,roster):
                if t is not None:
                    traces.append(t)
                sources.append(meta)
        files = {"events.json.gz":traces,"projection.json":dict(sources=sources,cohort_sha256=LOCK,
            upstream_project_sha256=digest(HERE.parent/"search_memory/project.py"),parser_sha256=digest(Path(__file__)))}
        for name,obj in files.items():
            if opt.verify:
                assert read(HERE/name)==obj
            else:
                (HERE/name).write_bytes(encode(name,obj))
        print(len(roster),len(traces),sum(len(t["events"]) for t in traces),digest(HERE/"events.json.gz"))
