"""Recover canonical blob path lists over anonymous Git smart HTTP for registered missing base SHAs."""
import gzip
import json
import os
import shutil
import subprocess
from pathlib import Path
from catalog import HERE, DEFAULT_CACHE, packed, digest

SAFE = dict(os.environ,GIT_TERMINAL_PROMPT="0",GCM_INTERACTIVE="never")
PREFIX = ["git","-c","credential.helper=","-c","protocol.version=2"]


def git(repo, *args):
    return subprocess.check_output(PREFIX+["-C",str(repo),*args], env=SAFE, stderr=None)


def ls(repo, sha):
    assert git(repo,"rev-parse","--verify",sha+"^{commit}").decode().strip() == sha
    paths=[]
    for z in git(repo,"ls-tree","-r","-z",sha).split(b"\0"):
        if not z:
            continue
        header, path = z.split(b"\t",1)
        if header.split()[1] == b"blob":
            paths.append(path.decode("utf8"))
    return sorted(paths)


def main():
    cache = DEFAULT_CACHE
    remote = "https://github.com/django/django.git"
    repo = cache/"django.git"
    initial=HERE/"api_inventory.json.gz"
    if not initial.exists():
        shutil.copyfile(HERE/"catalogs.json.gz",initial)
    inventory=json.loads(gzip.decompress(initial.read_bytes()))
    missing=[r for r in inventory["catalogs"] if r["repo"]=="django/django" and "paths" not in r]
    check=inventory["repo_checks"]["django/django"]["base"]
    shas = sorted({r["base"] for r in missing}|{check})
    if not repo.is_dir():
        subprocess.run(PREFIX+["init","--bare",str(repo)],check=True,env=SAFE,stdout=subprocess.DEVNULL)
        git(repo,"remote","add","origin",remote)
        git(repo,"config","remote.origin.promisor","true")
        git(repo,"config","remote.origin.partialclonefilter","blob:none")
    lacking=[]
    for sha in shas:
        if subprocess.run(PREFIX+["-C",str(repo),"rev-parse","--verify","--quiet",sha+"^{commit}"],env=dict(SAFE,GIT_NO_LAZY_FETCH="1"),stdout=subprocess.DEVNULL).returncode:
            lacking.append(sha)
    if lacking:
        git(repo,"fetch","--no-tags","--depth=1","--filter=blob:none","--no-write-fetch-head","origin",*lacking)
    control=next(r for r in inventory["catalogs"] if r["base"] == check)
    assert digest("\n".join(ls(repo,check)).encode()) == control["list_sha256"]
    for r in missing:
        base=r["base"]
        paths=ls(repo,base)
        blob=packed(paths)
        (cache/(base+".paths.gz")).write_bytes(blob)
        (cache/(base+".kind")).write_text("git",encoding="utf8")
        r.update(initial_api_error=r.pop("error"),source="git",url=remote,paths=len(paths),
                 list_sha256=digest("\n".join(paths).encode()),cached_bytes=len(blob),representation_sha256=digest(blob))
    inventory["git_check"] = dict(repo="django/django",base=check,sha256=control["list_sha256"],number_verified=len(ls(repo,check)),original_failures=len(missing))
    (HERE/"catalogs.json.gz").write_bytes(packed(inventory))
    print("Verified",len(shas),"Git trees; matching independent API control",check,"cache bytes",sum(p.stat().st_size for p in cache.rglob("*") if p.is_file()))


if __name__ == "__main__":
    main()
