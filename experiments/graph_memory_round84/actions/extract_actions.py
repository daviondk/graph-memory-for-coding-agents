"""Stream pinned Cursor runs, validate native search and read events, save opaque traces."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

import requests

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
OLD=EXP/"graph_memory_round83"/"behavior"
sys.path.insert(0,str(OLD))
import prepare_behavior as saved

archive=saved.archive
OBJECTS={
    "3":(12010720,"e910e992c938a27cb3d5d3c17d7d5bd8519abb93160369dc636d5b326f72fb25"),
    "4":(12607926,"0c89950f9198f3a18be8148d5f7865f1dd9ed972f80402f1ade7c2da568d41b7"),
}
require=saved.require


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def get(name):
    raw=(HERE/name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)


def put(name,value,verify):
    raw=(json.dumps(value,separators=(",",":"),sort_keys=True)+"\n").encode()
    file=HERE/name
    data=gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw
    if verify:
        require(file.read_bytes()==data,name)
    else:
        with file.open("xb") as f:
            f.write(data)


def inputs(verify):
    old_seal=saved.get("seal.json")["files"]
    require(all(digest(OLD/n)==old_seal[n] for n in ("prepare_behavior.py","roster.json.gz")),"R83 input parser")
    allowed={(v["task"],v["project"]) for v in saved.get("roster.json.gz").values() if v["status"]=="included"}
    allow=dict(allowed)
    require(len(allow)==len(allowed)==108,"108 allowed task/project pairs")
    ledger,bank,targets={},{},{}
    original=archive.OBJECTS
    try:
        # Keep the older extractor and byte-range/SHA checks intact; only select new pinned objects.
        archive.OBJECTS=OBJECTS
        with requests.Session() as session:
            for run in OBJECTS:
                seen=set()
                for row in archive.slices(session,run):
                    sid=archive.anon("trace",row["trajectory_id"])
                    task=archive.anon("task",row["instance_id"])
                    project=archive.anon("project",row["repository"] or "")
                    require(sid not in ledger and task not in seen,"unique session/task")
                    seen.add(task)
                    rec=dict(task=task,project=project,run=run,status="outside_R83_allowlist")
                    if (task,project) in allowed:
                        old_id,old_rec,grep=archive.project(row,run,allow)
                        require(old_id==sid and old_rec["status"]=="included","R82 search audit")
                        status,projected=saved.project(row,sid,grep)
                        rec["status"]=status
                        if projected is not None:
                            bank[sid],local,rec["counts"]=projected
                            targets[sid]=[[seq,res[0]] for seq,res in sorted(local.items())]
                    ledger[sid]=rec
                require(len(seen)==111,"author panel size")
    finally:
        archive.OBJECTS=original
    put("inputs.json.gz",bank,verify)
    put("targets.json.gz",targets,verify)
    put("roster.json.gz",ledger,verify)
    put("source.json",dict(revision=archive.REV,objects=OBJECTS,
                           r83={n:digest(OLD/n) for n in ("prepare_behavior.py","roster.json.gz","seal.json")},
                           r82_parser=digest(archive.HERE/"prepare.py"),
                           files={n:digest(HERE/n) for n in ("extract_actions.py","inputs.json.gz","targets.json.gz","roster.json.gz")}),verify)
    print("Projected sessions",len(bank),"of",len(ledger),Counter(v["status"] for v in ledger.values()))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    inputs(cli.parse_args().verify)

