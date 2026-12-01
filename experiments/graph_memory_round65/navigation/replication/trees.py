"""Verify complete git blob path catalogs on the exact disjoint task base commits."""
import concurrent.futures
import gzip
import json
import subprocess
import sys
import time
from pathlib import Path

HERE=Path(__file__).resolve().parent
PARENT=HERE.parent
sys.path.insert(0,str(PARENT))
from catalog import DEFAULT_CACHE,digest,packed
from canonical_git import git,ls,SAFE,PREFIX

COHORT=HERE.parents[1]/"transfer/cohort.json"
CACHE=DEFAULT_CACHE/"replication"
def cohort():
    raw=COHORT.read_bytes()
    assert digest(raw)=="65d384181872f66e181d29b4c21ec828d4fff7ee7f7e7ee2d7b9dde0eabc036a"
    return json.loads(raw)["tasks"]


def main():
    CACHE.mkdir(parents=True,exist_ok=True)
    cats=json.load(gzip.open(PARENT/"catalogs.json.gz","rt"))
    old={r["base"]:r for r in cats["catalogs"]}
    roster=cohort()
    groups={}
    for task in roster.values():
        groups.setdefault(task["repo"],set()).add(task["base"])
    def run(repo):
        remote="https://github.com/"+repo+".git"
        store=DEFAULT_CACHE/"django.git" if repo=="django/django" else CACHE/(repo.replace("/","__")+".git")
        if not store.is_dir():
            subprocess.run(PREFIX+["init","--bare",str(store)],check=True,env=SAFE,stdout=subprocess.DEVNULL)
            git(store,"remote","add","origin",remote)
            git(store,"config","remote.origin.promisor","true")
            git(store,"config","remote.origin.partialclonefilter","blob:none")
        control=cats["repo_checks"][repo]["base"]
        want=sorted(groups[repo]|{control})
        # Explicit local-only object checks.
        missing=[s for s in want if subprocess.run(PREFIX+["-C",str(store),"rev-parse","--verify","--quiet",s+"^{commit}"],
                      env=dict(SAFE,GIT_NO_LAZY_FETCH="1"),stdout=subprocess.DEVNULL).returncode]
        if missing:
            for n in range(3):
                try:
                    git(store,"fetch","--quiet","--no-tags","--depth=1","--filter=blob:none","--no-write-fetch-head","origin",*missing)
                    break
                except subprocess.CalledProcessError:
                    if n==2:
                        return {"repo":repo,"unavailable":want}
                    time.sleep(n+1)
        canonical=ls(store,control)
        check=digest("\n".join(canonical).encode())
        assert check==old[control]["list_sha256"],(repo,len(canonical))
        rec=[]
        for base in sorted(groups[repo]):
            paths=ls(store,base)
            blob=packed(paths)
            (CACHE/(base+".paths.gz")).write_bytes(blob)
            rec.append(dict(base=base,paths=len(paths),list_sha256=digest("\n".join(paths).encode()),bytes_sha256=digest(blob)))
        return dict(repo=repo,url=remote,control_base=control,control_paths=len(canonical),control_list_sha256=check,catalogs=rec)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        out=list(pool.map(run,sorted(groups)))
    (HERE/"catalogs.json.gz").write_bytes(packed(out))
    print("Repository controls:",len(out),"task base trees:",sum(len(r.get("catalogs",[])) for r in out),"unique expected:",len({t["base"] for t in roster.values()}))


if __name__=="__main__":
    main()
