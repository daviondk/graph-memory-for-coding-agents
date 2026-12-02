"""Select the single-address cold panel using metadata and source identities only."""
from collections import defaultdict, Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
R73=HERE.parents[1]/"graph_memory_round73"
sys.path.insert(0,str(R73/"position"))
from panel import windows,policies

def digest(s):return sha256(s.encode() if isinstance(s,str) else s).hexdigest()
def save(name,value,verify=False):
    path=HERE/name
    if name.endswith(".gz"):
        data=gzip.compress(json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode(),mtime=0)
    else:data=(json.dumps(value,ensure_ascii=True,sort_keys=True,indent=2)+"\n").encode()
    if verify:assert path.read_bytes()==data,name
    else:path.write_bytes(data)
def read(name):
    path=HERE/name
    return json.loads(gzip.decompress(path.read_bytes()) if name.endswith(".gz") else path.read_bytes())
def select():
    cells=defaultdict(dict)
    for w in windows():
        events=w["events"];n=len(events)
        if n<2:continue
        targets={p for d,row in events for p in row}
        for mode,fixed,groups in policies(w):
            g=len(groups)
            hb="2-4" if n<=4 else "5-8" if n<=8 else "9-12" if n<=12 else "13-16"
            gb="0-1" if g<=1 else "2-4" if g<=4 else "5-8" if g<=8 else "9-12" if g<=12 else "13-15"
            cell=(w["run"],mode,hb,gb)
            for p in targets:
                key=digest(f"R75-cold|{w['run']}|{mode}|{w['session']}|{w['stop']}|{p}")
                sid=w["task"];curr=cells[cell].get(sid)
                if curr and curr["sha"]<=key:continue
                cells[cell][sid]=dict(sha=key,run=w["run"],mode=mode,session=w["session"],task=sid,stop=w["stop"],hband=hb,gband=gb,
                                       target=p,events=events,fixed=fixed,groups=groups)
    return [v for k,variants in sorted(cells.items()) for v in sorted(variants.values(),key=lambda z:z["sha"])[:2]]
if __name__=="__main__":
    rows=select();save("roster.json.gz",rows,"--verify" in sys.argv)
    print("queries",len(rows),"tasks",len({r["task"] for r in rows}),"H",dict(sorted(Counter(len(r["events"]) for r in rows).items())),
          "g",dict(sorted(Counter(len(r["groups"]) for r in rows).items())))
