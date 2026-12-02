"""Independent, local-only check of per-repository prior membership and the small roster."""
from collections import Counter, defaultdict
from hashlib import sha256
import gzip
import json
import os
from pathlib import Path
import re
import sys
import polars as pl

HERE = Path(__file__).resolve().parent
BASE = Path(os.environ.get("VIBE_BENCHMARK", "D:/CodexResearch/x20-official-vibe/VibeMemBench/benchmark"))
TARGET_SHA = "22238743ca143276e3ff4616f569b3921c42945bfee1a6aa8fa376a02feebb98"
ITEM_PATH = re.compile(r"history/([^/]+)/([^/]+)/([^/]+)/([^/]+)\.traj\.json\Z")
PRID = re.compile(r"(.+)__(.+)-([0-9]+)\Z")


def addr(key):
    m=PRID.fullmatch(key)
    assert m and str(int(m[3])) == m[3]
    return (m[1].casefold(), m[2].casefold()), int(m[3])


def checksum_key(keys):
    return sha256(("\n".join(sorted(keys))+"\n").encode()).hexdigest()


def audit():
    raw=(HERE.parent/"manifest.json.gz").read_bytes()
    doc=json.loads(gzip.decompress(raw))
    assert doc["revision"]=="11164976b4f920cdb0d0cd570ca572e49acea1e8"
    source=BASE/"test.parquet"
    assert sha256(source.read_bytes()).hexdigest()==TARGET_SHA
    targets=list(pl.read_parquet(source,columns=["repo","instance_id"]).iter_rows())
    assert sorted(targets)==sorted(map(tuple,doc["targets"]))
    identities={}
    for repo,key in targets:
        slug,num=addr(key)
        assert tuple(s.casefold() for s in repo.split("/"))==slug
        assert (slug,num) not in identities
        identities[slug,num]=key
    rawfiles={}
    ids={}
    for path,size,oid,lfs in doc["items"]:
        m=ITEM_PATH.fullmatch(path)
        assert m and m[3]==m[4]
        slug,num=addr(m[3])
        assert "__".join(slug)==m[2].casefold()
        assert (slug,num) not in rawfiles and m[3] not in ids
        ids[m[3]]=(slug,num)
        rawfiles[slug,num]=dict(key=m[3],path=path,size=size)
    selected=set(); allkeys=set(); global_excluded=set(); pairs=Counter()
    repos=defaultdict(list)
    for (repo,num),target in sorted(identities.items()):
        prior={k for k in rawfiles if k[0]==repo and k[1]<num}
        excluded=prior&identities.keys()
        allowed=prior-excluded
        allkeys.update(allowed)
        global_excluded.update(excluded)
        two=sorted(allowed,key=lambda x:-x[1])[:2]
        selected.update(two)
        pairs["before_global_exclusion"]+=len(prior)
        pairs["removed_target_pairings"]+=len(excluded)
        pairs["after_global_exclusion"]+=len(allowed)
        pairs["two_priors"]+=len(two)==2
        repos["/".join(repo)].append(dict(target=target,pr=num,allowed=len(allowed),
                            nearest=[rawfiles[k]["key"] for k in two],
                            allowed_sha256=checksum_key(rawfiles[k]["key"] for k in allowed)))
    peek=sorted(selected,key=lambda k:sha256(("vibe74/"+rawfiles[k]["path"]).encode()).hexdigest())
    taken=set();used=0; exceeded=0
    for k in peek:
        size=rawfiles[k]["size"]
        if size is not None and 0<=size<=512*1024 and used+size<=24*1024**2:
            taken.add(k);used+=size
        elif size is not None and size<=512*1024:
            exceeded+=1
    full={k for k in allkeys if 0<=rawfiles[k]["size"]<=64000000}
    missing=[]
    for k in sorted(full):
        local=BASE/rawfiles[k]["path"]
        if not local.is_file() or local.stat().st_size!=rawfiles[k]["size"]:missing.append(rawfiles[k]["key"])
    small_coverage=Counter()
    full_coverage=Counter()
    for rows in repos.values():
        for row in rows:
            pr=row["pr"];slug,_=addr(row["target"])
            small_coverage[str(sum(ids[name] in taken for name in row["nearest"]))]+=1
            full_coverage[str(min(2,sum((sl==slug and n<pr) for sl,n in full)))]+=1
    return dict(targets=len(targets),target_sha256=TARGET_SHA,manifest_sha256=sha256(raw).hexdigest(),
        repositories=len(repos),history_items=len(ids),pairs=dict(pairs),
        permitted_unique=len(allkeys),removed_target_unique=len(global_excluded),
        full_within_64000000_bytes=len(full),full_missing_or_wrong_size=missing,
        full_over_cap=[{"id":rawfiles[k]["key"],"size":rawfiles[k]["size"]} for k in sorted(allkeys-full)],
        nearest_unique=len(selected),nearest_small_loaded=len(taken),
        nearest_size_budget_exclusions=exceeded,nearest_bytes=used,nearest_per_target=dict(small_coverage),
        full_per_target_0_1_2plus=dict(full_coverage),repos=dict(repos),
        allowed_ids_sha256=checksum_key(rawfiles[k]["key"] for k in allkeys),
        full_ids_sha256=checksum_key(rawfiles[k]["key"] for k in full),
        small_ids_sha256=checksum_key(rawfiles[k]["key"] for k in taken))


if __name__=="__main__":
    result=audit()
    data=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"inventory.json"
    if "--verify" in sys.argv:assert file.read_bytes()==data
    else:file.write_bytes(data)
    print({k:v for k,v in result.items() if k!="repos"})

