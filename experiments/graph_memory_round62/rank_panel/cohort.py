"""Register a new ranking panel, collect only commit and tree objects, and seal the event histories."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import gzip
from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory
import zipfile

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round60/panel"))
from sources import inventory
from collect import canonical, git, load, remote, save, snapshot

PRIMARY=("pypa/installer","tox-dev/platformdirs","python-jsonschema/referencing",
         "python-excel/xlrd","PyCQA/pycodestyle","agronholm/exceptiongroup")
RESERVE=("tartley/colorama","PyCQA/pyflakes")
PROTO="263d20ed36df09690b48e2b1ceb0e7adff7cad99d8a7592cd686fcced9a638c4"
TEXT={".json",".jsonl",".gz",".txt",".py",".md",".csv",".tsv",".toml",".yaml",".yml",".log",
      ".tex",".html",".bib",".sqlite",".sqlite3",".parquet",".zip"}
NEEDLES={s.casefold():tuple(b.encode() for b in (s.casefold(),s.casefold().replace("/","__"))) for s in PRIMARY}


def terms(f):
    found=set()
    prev=b""
    while data:=f.read(1<<20):
        data=prev+data.lower()
        for slug,terms in NEEDLES.items():
            if slug not in found and (terms[0] in data or terms[1] in data):
                found.add(slug)
        prev=data[-90:]
    return found


def search_file(path):
    hits=[]
    if path.suffix==".zip":
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                ext=Path(info.filename).suffix
                if not info.is_dir() and ext in TEXT and ext!=".zip":
                    with archive.open(info) as member:
                        if ext==".gz":
                            with gzip.GzipFile(fileobj=member) as stream:
                                found=terms(stream)
                        else:
                            found=terms(member)
                    if found:
                        hits.append((info.filename,sorted(found)))
    else:
        with (gzip.open(path,"rb") if path.suffix==".gz" else path.open("rb")) as source:
            found=terms(source)
            if found:
                hits.append(("",sorted(found)))
    return path.relative_to(EXP).as_posix(),hits


def exclusion():
    old=load(HERE.parent/"confirmation/selection.json")["prior"]
    old["graph_memory_round62/confirmation/heads.json"]=sorted(load(HERE.parent/"confirmation/heads.json"))
    names={slug.casefold() for roster in old.values() for slug in roster}
    assert len(names)==90 and names.isdisjoint(s.casefold() for s in PRIMARY+RESERVE)
    # The current round is concurrently active. Its two completed panel manifests
    # and the linked quality protocols define the repositories it already used.
    branches=[x for x in EXP.iterdir() if x.is_dir() and x!=HERE.parent]
    paths=sorted(p for b in branches for p in b.rglob("*") if p.is_file() and p.suffix.lower() in TEXT)
    hits={}
    with ThreadPoolExecutor(max_workers=5) as pool:
        for path,found in pool.map(search_file,paths,buffersize=32):
            if found:
                hits[path]=found
    types=Counter(p.suffix for p in paths)
    external_protocols={}
    for folder in ("quality/PROTOCOL_RU.md","online_ranking/PROTOCOL_RU.md","online_ranking/TRANSFER_CONTROL_RU.md"):
        f=HERE.parent/folder
        data=f.read_bytes().replace(b"\r\n",b"\n")
        external_protocols[folder]=sha256(data).hexdigest()
    reused="agronholm/exceptiongroup"
    warning_repo="python-jsonschema/referencing"
    logfile="graph_memory_round15/test_receipts/calls.gz"
    mentioned={slug for entries in hits.values() for _,slugs in entries for slug in slugs}
    graded=load(EXP/"graph_memory_round1/exposure_real/results.json")
    assert graded["byrepo"]["agronholm__exceptiongroup"]["tasks"]==32
    assert mentioned=={reused,warning_repo}
    assert [path for path,entries in hits.items() if any(warning_repo in slugs for _,slugs in entries)]==[logfile]
    logs=gzip.decompress((EXP/logfile).read_bytes()).lower()
    notice=b"jsonschema.refresolver is deprecated as of v4.18.0, in favor of the https://github.com/"+warning_repo.encode()
    assert logs.count(notice)==logs.count(warning_repo.encode())==26
    eligible=[name for name in PRIMARY if name.casefold()!=reused]
    audit=dict(prior_rosters=old,prior_unique=len(names),scanned_files=len(paths),extension_counts=dict(types),
               exact_slug_mentions=hits,current_ranking_protocol_sha256=external_protocols,eligible_primary=eligible,
               reused_target=reused,dependency_notice_only={warning_repo:26},
               eligibility_sha256=sha256((HERE/"ELIGIBILITY_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest())
    save(HERE/"exclusion.json",audit)
    return eligible


def retry(call,*args):
    failures=[]
    for delay in (0,1,3):
        time.sleep(delay)
        try:
            return call(*args),failures
        except (OSError,ValueError,RuntimeError,AssertionError) as err:
            failures.append(str(err))
        except Exception as err:
            # Git transport errors arrive as CalledProcessError or TimeoutExpired.
            failures.append(repr(err))
    return None,failures


def pin():
    if (HERE/"heads.json").exists():
        raise SystemExit("The panel already has a frozen set of heads.")
    eligible=exclusion()
    failures={}
    heads={}
    for slug in (*eligible,*RESERVE):
        if len(heads)==len(eligible):
            break
        head,errors=retry(remote,slug)
        if errors:
            failures[slug]=errors
        if head:
            heads[slug]=head
    if len(heads)<4:
        raise ValueError("Too few available primary or reserve sources")
    save(HERE/"heads.json",heads)
    checksum=sha256(canonical(heads)).hexdigest()
    save(HERE/"selection.json",dict(protocol=PROTO,head_manifest_sha256=checksum,selected=list(heads),
                                    technical_failures=failures,exclusion_sha256=sha256(canonical(load(HERE/"exclusion.json"))).hexdigest()))
    print("Pinned",len(heads),"heads",checksum)


def fetch_one(slug,head):
    with TemporaryDirectory(prefix="mirror-",dir=HERE) as folder:
        rows,limits,proof,size=snapshot(slug,head,folder)
        kinds=Counter(git("cat-file","--batch-all-objects","--batch-check=%(objecttype)",
                          repo=Path(folder)/"repo").decode().splitlines())
        assert kinds["commit"] and kinds["tree"] and set(kinds)<={"commit","tree","tag"}
        assert size<=100*1024**2
    return rows,dict(pin=limits,proof=proof,stored_object_types=dict(kinds),temporary_bytes=size)


def collect(mode):
    selection=load(HERE/"selection.json")
    heads=load(HERE/"heads.json")
    assert selection["head_manifest_sha256"]==sha256(canonical(heads)).hexdigest()
    assert selection["exclusion_sha256"]==sha256(canonical(load(HERE/"exclusion.json"))).hexdigest()
    assert selection["protocol"]==PROTO
    archive=HERE/"events.json.gz"
    record=HERE/"raw-objects.json"
    data=load(archive) if archive.exists() else {}
    proofs=load(record) if record.exists() else {}
    for slug in selection["selected"]:
        if mode=="local" or (mode=="collect" and slug in data and slug in proofs):
            continue
        result,errors=retry(fetch_one,slug,heads[slug])
        if result is None:
            raise RuntimeError((slug,errors))
        rows,audit=result
        if mode=="network":
            assert rows==data[slug] and audit["proof"]==proofs[slug]["proof"] and audit["pin"]==proofs[slug]["pin"]
        else:
            data[slug],proofs[slug]=rows,{**audit,"retries":errors}
            save(archive,data)
            save(record,proofs)
    assert set(data)==set(proofs)==set(heads)
    per_repo={}
    for slug,rows in data.items():
        lock=proofs[slug]["pin"]
        assert rows[-1][0]==lock["head"]==heads[slug]["head"]
        assert len(rows)==lock["transitions"]==proofs[slug]["proof"]["transitions"]<=1024
        assert all(paths==sorted(set(paths)) and all(p.endswith(".py") for p in paths) for _,paths in rows)
        assert not proofs[slug]["stored_object_types"].get("blob",0)
        per_repo[slug]=inventory(rows)
    metrics={key:sum(repo[key] for repo in per_repo.values()) for key in next(iter(per_repo.values()))}
    result=dict(archive_sha256=sha256(archive.read_bytes()).hexdigest(),
                canonical_events_sha256=sha256(canonical(data)).hexdigest(),per_project=per_repo,
                inventory=metrics,protocol=PROTO,heads_sha256=selection["head_manifest_sha256"])
    if mode=="collect":
        save(HERE/"panel.json",result)
    else:
        assert result==load(HERE/"panel.json")
    print(mode, result["archive_sha256"],"B positions",metrics["post_dense"])


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("pin","collect","local","network"))
    mode=p.parse_args().mode
    assert sha256((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==PROTO
    if mode=="pin":
        pin()
    else:
        collect(mode)
