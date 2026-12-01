"""Cross-check the streaming implementation against the previously frozen R65 forecasts, using one issue per project."""
import argparse
import gzip
import json
from concurrent.futures import ThreadPoolExecutor

from freeze import EXP, HERE, NAV, digest, read, retrieve, rollout
from inventory import DEFAULT_CACHE


def compare():
    old=EXP/"graph_memory_round65"
    roster=read(old/"transfer/cohort.json")["tasks"]
    groups={}
    for issue,t in roster.items():
        groups.setdefault(t["repo"],[]).append(issue)
    issues=sorted(min(v) for v in groups.values())
    tasks=[(q,a,roster[q]) for q in issues for a in sorted(roster[q]["models"])]
    cats={c["base"]:c for row in read(NAV/"replication/catalogs.json.gz") for c in row.get("catalogs",[])}
    fresh=read(old/"combined/external-predictions.json.gz")
    stale=read(old/"combined/external-stale.json.gz")
    official=read(old/"combined/external-grades.json.gz")
    rows={r["q"]:r for r in official}
    projects={}
    with ThreadPoolExecutor(8) as pool:
        for q,a,events,receipt in pool.map(retrieve,tasks):
            assert "sha256" in receipt
            cat=cats[roster[q]["base"]]
            blob=(DEFAULT_CACHE/"replication"/(cat["base"]+".paths.gz")).read_bytes()
            assert digest(blob)==cat["bytes_sha256"]
            fs,each,obs=rollout(events,json.loads(gzip.decompress(blob)))
            k=q+"/"+a+"/"
            available=[(name,f) for name,f in fresh.items() if name.startswith(k)]
            for name,f in available:
                step=int(name.split("/")[-1])
                cur,found,stored=each[step]
                base,keep,imports,fake,_=fs[cur]
                assert cur==f["source"] and (len(base),keep,imports,fake,found)==(f["pool"],f["keep"],f["imports"],f["fake"],f["search"])
                assert stored==stale[name]["search"]
            seen=set()
            aligned=0
            for i,(step,kind,path) in enumerate(obs):
                if i and kind=="open":
                    rec=rows[k+str(step)]
                    cur,found,_=each[step]
                    base=fs[cur][0]
                    before=base.index(path)+1 if path in base else 0
                    assert (before,path not in seen)==(rec["ranks"]["base"],rec["novel"])
                    aligned+=1
                seen.add(path)
            assert aligned==sum(name.startswith(k) for name in rows)
            proj=roster[q]["repo"]
            projects.setdefault(proj,[]).append(dict(issue=q,actor=a,common_steps=len(available),aligned_targets=aligned))
    return dict(issues=issues,projects=projects,common_steps=sum(v["common_steps"] for xs in projects.values() for v in xs),
                aligned_targets=sum(v["aligned_targets"] for xs in projects.values() for v in xs))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    obj=compare()
    data=(json.dumps(obj,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"transfer_check.json"
    if args.verify:
        assert data==file.read_bytes()
    else:
        file.write_bytes(data)
    print(obj["common_steps"],"previous forecasts and",obj["aligned_targets"],"previous ranked targets aligned")
