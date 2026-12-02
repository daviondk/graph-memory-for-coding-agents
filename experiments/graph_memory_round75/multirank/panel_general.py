"""Input-only selection and deterministic withholding of previously enabled groups."""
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

def h(x):return sha256(x.encode()).hexdigest()
def save(name,v,verify=False):
    data=json.dumps(v,ensure_ascii=True,sort_keys=True,indent=None if name.endswith(".gz") else 2).encode()
    file=HERE/name
    if name.endswith(".gz"):data=gzip.compress(data,mtime=0)
    else:data+=b"\n"
    if verify:assert file.read_bytes()==data
    else:file.write_bytes(data)
def read(file):
    file=Path(file);b=file.read_bytes()
    return json.loads(gzip.decompress(b) if file.suffix==".gz" else b)
def choose():
    exclude={w["task"] for w in read(HERE.parent/"cold/roster.json.gz")}
    cells=defaultdict(dict)
    for w in windows():
        if w["task"] in exclude:continue
        for mode,f,gs in policies(w):
            g=len(gs)
            if not g:continue
            base={p for n,(_,row) in enumerate(w["events"]) if f&(1<<n) for p in row}
            total={p for _,row in w["events"] for p in row}
            for p in total:
                band="1-3" if g<=3 else "4-7" if g<=7 else "8-15"
                grp=w["run"],mode,band,p in base;task=w["task"]
                key=h(f"R75-general|{w['run']}|{mode}|{w['session']}|{w['stop']}|{p}")
                if task in cells[grp] and cells[grp][task]["sha"]<=key:continue
                k=int(h("start-count|"+key)[:8],16)%((g+1)//2)+1
                dropped=sum(1<<j for j in sorted(range(g),key=lambda j:h("start-group|"+key+"|"+str(j)))[:k])
                cells[grp][task]=dict(sha=key,run=w["run"],mode=mode,session=w["session"],task=task,stop=w["stop"],
                        events=w["events"],fixed=f,groups=gs,target=p,pinned_target=p in base,start_dropped=dropped)
    result=[v for _,options in sorted(cells.items()) for v in sorted(options.values(),key=lambda z:z["sha"])[:3]]
    assert not {x["task"] for x in result}&exclude
    return result
if __name__=="__main__":
    r=choose();save("roster.json.gz",r,"--verify" in sys.argv)
    print("qualified",len(r),"windows",len({(w["run"],w["session"],w["stop"]) for w in r}),
          "tasks",len({w["task"] for w in r}),"g",dict(sorted(Counter(len(w["groups"]) for w in r).items())))
