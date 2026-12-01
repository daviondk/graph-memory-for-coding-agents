"""Read canonical blob names at pinned commits and verify prior independent inventory checks."""
import argparse
import gzip
import json
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
NAV = EXP/"graph_memory_round65/navigation"
CACHE = Path("D:/CodexResearch/x20-r67-unseen")
sys.path.insert(0,str(NAV))
from catalog import DEFAULT_CACHE, digest, packed
from canonical_git import git, ls, SAFE, PREFIX

def read(path):
    b = path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)

def assemble():
    CACHE.mkdir(parents=True,exist_ok=True)
    prior = read(NAV/"catalogs.json.gz")
    old_cats = {r["base"]:r for r in prior["catalogs"]}
    groups = defaultdict(set)
    for task in read(HERE/"cohort.json")["tasks"].values():
        groups[task["repo"]].add(task["base"])
    def project(repo):
        store = DEFAULT_CACHE/("django.git" if repo=="django/django" else "replication/"+repo.replace("/","__")+".git")
        if not store.exists():
            store = CACHE/(repo.replace("/","__")+".git")
            if not store.exists():
                subprocess.run(PREFIX+["init","--bare",str(store)],env=SAFE,check=True,stdout=subprocess.DEVNULL)
                git(store,"remote","add","origin","https://github.com/"+repo+".git")
                git(store,"config","remote.origin.promisor","true")
                git(store,"config","remote.origin.partialclonefilter","blob:none")
        control = prior["repo_checks"][repo]["base"]
        want = sorted(groups[repo] | {control})
        missing = [s for s in want if subprocess.run(PREFIX+["-C",str(store),"rev-parse","--verify","--quiet",s+"^{commit}"],
            env=dict(SAFE,GIT_NO_LAZY_FETCH="1"),stdout=subprocess.DEVNULL).returncode]
        if missing:
            for n in range(3):
                try:
                    git(store,"fetch","--quiet","--no-tags","--depth=1","--filter=blob:none","--no-write-fetch-head","origin",*missing)
                    break
                except subprocess.CalledProcessError:
                    if n==2:
                        return dict(repo=repo,error="git fetch failed",unavailable=sorted(groups[repo]))
                    time.sleep(n+1)
        verified = digest("\n".join(ls(store,control)).encode())
        assert verified==old_cats[control]["list_sha256"]
        records=[]
        for base in sorted(groups[repo]):
            paths = ls(store,base)
            blob = packed(paths)
            (CACHE/(base+".paths.gz")).write_bytes(blob)
            records.append(dict(base=base,paths=len(paths),list_sha256=digest("\n".join(paths).encode()),bytes_sha256=digest(blob)))
        return {"repo":repo,"control_base":control,"control_list_sha256":verified,"catalogs":records}
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(project, sorted(groups)))

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    records=assemble()
    path=HERE/"catalogs.json.gz"
    if args.verify:
        assert read(path)==records
    else:
        path.write_bytes(packed(records))
    print("Source catalogs",sum(len(r.get("catalogs",[])) for r in records),"projects",len(records),"errors",sum("error" in r for r in records))
