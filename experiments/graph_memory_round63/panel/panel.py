"""Pin public heads as one manifest and project their first-parent history twice."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from pathlib import Path
from shutil import disk_usage
from subprocess import SubprocessError
import sys
from tempfile import TemporaryDirectory
from time import sleep

from overlap import PRIMARY, RESERVE

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round60/panel"))
from sources import inventory
from collect import canonical,git,load,remote,save,snapshot

PROTOCOL="65fd22a9366fc77499eb959cbeca46d85c39d2e34a2407c1ef3cedbaa3beed0b"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def retry(action,*args):
    failures=[]
    for delay in (0,1,3):
        sleep(delay)
        try:
            return action(*args),failures
        except (SubprocessError, OSError, RuntimeError) as err:
            failures.append(repr(err))
    return None,failures


def select():
    assert not (HERE/"heads.json").exists(), "heads already pinned"
    exclusions=load(HERE/"exclusion.json")
    eligibility=load(HERE/"eligibility.json")
    assert set(eligibility)==set(PRIMARY+RESERVE)
    overlaps={slug for hits in exclusions["exact_slug_mentions"].values() for slugs in hits.values() for slug in slugs}
    assert overlaps=={slug for slug,status in eligibility.items() if status!="no_match"}
    core=[slug for slug in PRIMARY if eligibility[slug] in ("no_match","dependency_only")]
    fallback=[slug for slug in RESERVE if eligibility[slug] in ("no_match","dependency_only")]
    heads,attempts={},{}
    for slug in (*core,*fallback):
        if len(heads)==len(core):
            break
        ref,failures=retry(remote,slug)
        if failures:
            attempts[slug]=failures
        if ref:
            heads[slug]=ref
    if not heads:
        raise RuntimeError("No accessible project")
    save(HERE/"heads.json",heads)
    save(HERE/"selection.json",dict(protocol=PROTOCOL,selected=list(heads),technical_attempts=attempts,
                                   heads_sha256=digest(HERE/"heads.json"),exclusion_sha256=digest(HERE/"exclusion.json"),
                                   eligibility_sha256=digest(HERE/"eligibility.json")))
    print("Pinned",len(heads),"heads",digest(HERE/"heads.json"),flush=True)


def fetch(slug,head):
    if disk_usage(HERE).free < 110*1024**2:
        raise OSError("Temporary free space below one mirror's size budget")
    with TemporaryDirectory(prefix="mirror-",dir=HERE) as tmp:
        rows,limits,proof,size=snapshot(slug,head,tmp)
        by_type=Counter(git("cat-file","--batch-all-objects","--batch-check=%(objecttype)",
                            repo=Path(tmp)/"repo").decode().splitlines())
        assert by_type["commit"] and by_type["tree"] and set(by_type)<={"tree","commit","tag"}
    return rows,dict(pin=limits,proof=proof,object_types=dict(by_type),mirror_bytes=size)


def collect(mode):
    source=load(HERE/"selection.json")
    for field,name in (("heads_sha256","heads.json"),("eligibility_sha256","eligibility.json"),("exclusion_sha256","exclusion.json")):
        assert source[field]==digest(HERE/name)
    assert source["protocol"]==PROTOCOL
    heads=load(HERE/"heads.json")
    assert set(source["selected"])==set(heads)
    archive,records=HERE/"events.json.gz",HERE/"raw-objects.json"
    if mode=="collect":
        if archive.exists():
            raise SystemExit("Use local or network mode for the sealed panel")
        data={}
        proofs={}
    else:
        data,proofs=load(archive),load(records)
    second={}
    for slug in source["selected"]:
        if mode=="local":
            continue
        result,failures=retry(fetch,slug,heads[slug])
        if result is None:
            raise RuntimeError((slug,failures))
        rows,receipt=result
        if mode=="collect":
            data[slug],proofs[slug]=rows,dict(**receipt,retries=failures)
        else:
            assert rows==data[slug] and receipt["pin"]==proofs[slug]["pin"]
            assert receipt["proof"]==proofs[slug]["proof"]
            second[slug]=dict(transition_sha256=sha256(canonical(rows)).hexdigest(),
                              object_types=receipt["object_types"],mirror_bytes=receipt["mirror_bytes"],
                              verified=len(rows),retries=failures)
        print(mode,slug,len(rows),flush=True)
    assert set(heads)==set(data)==set(proofs)
    summary={}
    for slug,rows in data.items():
        p=proofs[slug]
        assert p["pin"]["head"]==heads[slug]["head"]==rows[-1][0]
        assert len(rows)==len({sha for sha,_ in rows})==p["pin"]["transitions"]==p["proof"]["transitions"]<=1024
        assert p["object_types"].get("blob",0)==0
        assert all(paths==sorted(set(paths)) and all(path.endswith(".py") for path in paths) for _,paths in rows)
        summary[slug]=inventory(rows)
    if mode=="collect":
        save(records,proofs)
        save(archive,data)
    result=dict(per_project=summary,totals=dict(sum((Counter(v) for v in summary.values()),Counter())),
                protocol=PROTOCOL,heads_sha256=source["heads_sha256"],archive_sha256=digest(archive),
                canonical_events_sha256=sha256(canonical(data)).hexdigest())
    if mode=="collect":
        save(HERE/"panel.json",result)
    else:
        assert result==load(HERE/"panel.json")
        verification=HERE/"independent-refetch.json"
        if mode=="network" and not verification.exists():
            save(verification,dict(archive_sha256=result["archive_sha256"],projects=second))
        report=load(verification)
        assert report["archive_sha256"]==digest(archive) and set(report["projects"])==set(data)
        for slug,receipt in report["projects"].items():
            assert receipt["transition_sha256"]==sha256(canonical(data[slug])).hexdigest()
            assert receipt["verified"]==len(data[slug]) and receipt["object_types"].get("blob",0)==0
    print(result["archive_sha256"],result["totals"],flush=True)


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("pin","collect","network","local"))
    mode=parser.parse_args().mode
    assert sha256((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==PROTOCOL
    if mode=="pin":
        select()
    else:
        collect(mode)
