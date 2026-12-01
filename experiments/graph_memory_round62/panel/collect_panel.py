"""Freeze new sources, then collect first-parent path deltas without retrieving any source blob."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
R60=EXP/"graph_memory_round60/panel"
sys.path.insert(0,str(R60))
from sources import inventory
from collect import canonical,git,load,save,remote,snapshot

PROJECTS=("python-humanize/humanize","executablebooks/mdit-py-plugins","PyCQA/docformatter",
          "pyexcel/pyexcel","cldf/pycldf","mcmtroffaes/sphinxcontrib-bibtex")
PROTOCOL="70c5c8afd6054f20abe6f46462e1ea27f8064d86c9f0e2fb735028854f781c9f"
EXTENSIONS={".json",".jsonl",".gz",".md",".py",".tex",".txt"}


def overlap():
    old=load(R60/"panel.json")
    rosters=dict(old["source_rosters"])
    rosters["graph_memory_round60/panel/heads.json"]=sorted(load(R60/"heads.json"))
    rosters["graph_memory_round57/agent_trace/prefixes.json.gz"]=sorted({t["repo"] for t in load(EXP/"graph_memory_round57/agent_trace/prefixes.json.gz")})
    rosters["graph_memory_round61/search_transfer/cohort.json"]=sorted({t["repo"] for t in load(EXP/"graph_memory_round61/search_transfer/cohort.json")["tasks"].values()})
    prior={s.casefold() for subset in rosters.values() for s in subset}
    assert prior.isdisjoint(p.casefold() for p in PROJECTS)
    needles=tuple(s.lower().encode() for p in PROJECTS for s in (p,p.replace("/","__")))
    count=0
    for i in range(57,62):
        for f in (EXP/f"graph_memory_round{i}").rglob("*"):
            if not f.is_file() or f.suffix not in EXTENSIONS:
                continue
            count+=1
            prev=b""
            with (gzip.open(f,"rb") if f.suffix==".gz" else f.open("rb")) as source:
                while data:=source.read(1<<20):
                    chunk=prev+data.lower()
                    assert not any(term in chunk for term in needles),f"previous source mentions candidate slug: {f}"
                    prev=chunk[-68:]
    return dict(unique_normalized_projects=len(prior),source_rosters=rosters,checked_prior_text_archives=count)


def pin():
    if (HERE/"heads.json").exists():
        raise SystemExit("Panel already pinned. The existing origins cannot be overwritten by this command.")
    prior=overlap()
    pins={name:remote(name) for name in PROJECTS}
    save(HERE/"heads.json",pins)
    save(HERE/"selection.json",dict(protocol=PROTOCOL,heads_sha256=sha256(canonical(pins)).hexdigest(),**prior))
    print("Pinned",len(pins),"prior named repositories",prior["unique_normalized_projects"],flush=True)


def collect(mode):
    pins=load(HERE/"heads.json")
    sel=load(HERE/"selection.json")
    assert set(pins)==set(PROJECTS)
    assert sel["protocol"]==PROTOCOL and sel["heads_sha256"]==sha256(canonical(pins)).hexdigest()
    archive=HERE/"events.json.gz"
    audit=HERE/"raw-objects.json"
    data=load(archive) if archive.exists() else {}
    proofs=load(audit) if audit.exists() else {}
    for name in PROJECTS:
        if mode=="local" or (mode=="collect" and name in data and name in proofs):
            continue
        with TemporaryDirectory(prefix="mirror-",dir=HERE) as folder:
            rows,lock,proof,size=snapshot(name,pins[name],folder)
            obj=Counter(git("cat-file","--batch-all-objects","--batch-check=%(objecttype)",repo=Path(folder)/"repo").decode().splitlines())
            assert obj["commit"] and obj["tree"] and set(obj)<={"commit","tree","tag"}
            assert size<=100*1024**2
        if mode=="network":
            assert rows==data[name] and lock==proofs[name]["pin"] and proof==proofs[name]["proof"]
        else:
            data[name]=rows
            proofs[name]=dict(pin=lock,proof=proof,stored_object_types=dict(obj),temporary_bytes=size)
            save(archive,data)
            save(audit,proofs)
        print(name,len(rows),"first-parent transitions",size,"bytes",flush=True)
    assert set(pins)==set(data)==set(proofs)
    summary={}
    for repo,stream in data.items():
        lock=proofs[repo]["pin"]
        assert lock["head"]==stream[-1][0]==pins[repo]["head"] and len(stream)==lock["transitions"]<=1024
        assert all(paths==sorted(set(paths)) and all(p.endswith(".py") for p in paths) for _,paths in stream)
        assert not proofs[repo]["stored_object_types"].get("blob",0)
        summary[repo]=inventory(stream)
    result=dict(per_project=summary,totals=dict(sum((Counter(v) for v in summary.values()),Counter())),
                protocol_sha256_lf=PROTOCOL,heads_sha256=sel["heads_sha256"],
                canonical_events_sha256=sha256(canonical(data)).hexdigest(),archive_sha256=sha256(archive.read_bytes()).hexdigest())
    if mode=="collect":
        save(HERE/"panel.json",result)
    else:
        assert result==load(HERE/"panel.json")
    print(result["totals"],result["archive_sha256"])


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode",choices=("pin","collect","local","network"))
    args=ap.parse_args()
    assert sha256((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==PROTOCOL
    if args.mode=="pin":
        pin()
    else:
        collect(args.mode)
