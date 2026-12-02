from collections import Counter
import hashlib
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
sys.path.insert(0,str(ROUND))
sys.path.insert(0,str(ROUND/"native"))
from io72 import read,save
from cohort import KNOWN

def sha(buf):return hashlib.sha256(buf).hexdigest()

def select():
    excluded=set(KNOWN)
    for name in ("cohort.json","alt-cohort.json"):
        excluded.update(r["id"] for r in read(ROUND/"native"/name)["roster"])
    excluded.update(r["id"] for r in read(ROUND/"actions/roster.json.gz"))
    excluded.update(r["id"] for r in read(ROUND/"registers/roster.json.gz")["rows"])
    allrows=[r for r in read(ROUND/"native/alt-ledger.json.gz") if r["status"]=="eligible" and "codestory" in r["release"]]
    chosen=sorted((r for r in allrows if r["id"] not in excluded),key=lambda r:r["key"])
    assert len({r["id"] for r in chosen})==len(chosen)
    names=["native/alt-ledger.json.gz","native/alt_extract.py","native/alt_predict.py","native/cohort.json","native/alt-cohort.json",
           "actions/roster.json.gz","registers/roster.json.gz","actions/model.py","registers/forecast.py"]
    return dict(rows=chosen,eligible=len(allrows),excluded=len(allrows)-len(chosen),repos=dict(Counter(r["repo"] for r in chosen)),
                sources={f:sha((ROUND/f).read_bytes()) for f in names})

if __name__=="__main__":
    v=select();save(HERE/"roster.json.gz",v,"--verify" in sys.argv);print(len(v["rows"]),v["repos"])
