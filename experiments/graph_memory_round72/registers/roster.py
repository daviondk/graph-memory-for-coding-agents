from collections import Counter
import hashlib
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
sys.path.insert(0,str(ROUND))
sys.path.insert(0,str(ROUND/"native"))
from io72 import read,save
from cohort import KNOWN,RELEASES

def sha(buf):
    return hashlib.sha256(buf).hexdigest()

def select():
    old={"known":set(KNOWN)}
    for fn in ("cohort.json","alt-cohort.json"):
        old[fn]={r["id"] for r in read(ROUND/"native"/fn)["roster"]}
    old["actions"]={r["id"] for r in read(ROUND/"actions/roster.json.gz")}
    excluded=set.union(*old.values());ledger=read(ROUND/"native/source-ledger.json.gz")
    candidates=[r for r in ledger if r["status"]=="eligible" and r["id"] not in excluded]
    seen=set();rows=[];skips=[]
    for r in sorted(candidates,key=lambda x:(RELEASES.index(x["release"]),x["key"])):
        if r["id"] in seen:skips.append(r["key"]);continue
        seen.add(r["id"]);rows.append(r)
    assert not excluded&seen and len(rows)==len(seen)
    files=["native/source-ledger.json.gz","native/cohort.py","native/cohort.json","native/alt-cohort.json","actions/roster.json.gz","actions/model.py","actions/training.json","actions/project.py","native/predict.py","native/extract.py"]
    return dict(rows=rows,eligible_objects=len(candidates),discarded_duplicate_keys=skips,prior_counts={k:len(v) for k,v in old.items()},
                by_repo=dict(Counter(r["repo"] for r in rows)),by_release=dict(Counter(r["release"] for r in rows)),sources={f:sha((ROUND/f).read_bytes()) for f in files})

if __name__=="__main__":
    r=select();save(HERE/"roster.json.gz",r,"--verify" in sys.argv);print(r["eligible_objects"],len(r["rows"]),r["by_repo"],r["by_release"])
