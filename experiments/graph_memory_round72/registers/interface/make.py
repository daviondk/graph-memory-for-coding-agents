"""Select short authentic ancestor chains to illustrate the archived, previously graded transitions."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
REG=HERE.parent
MODES=("k2","k3","lru9","full")
TYPES=("read","edit")
SELECTION=(
    ("capacity","Queue capacity",lambda r,s:0<r["ranks"]["k3"] and not r["ranks"]["k2"]),
    ("coverage","A ranked search",lambda r,s:0<r["ranks"]["k3"] and not r["ranks"]["lru9"]),
    ("recent","The latest address",lambda r,s:r["ranks"]["lru9"]==1 and r["ranks"]["k3"]!=1),
    ("absent","An unseen address",lambda r,s:not r["covered"]["full"] and len(s["pred"]["k3"])==3 and len(s["pred"]["lru9"])==3),
    ("different","Full-history comparison",lambda r,s:s["pred"]["k3"]!=s["pred"]["full"]),
)


def read(path):
    data=path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def store(name,data,verify):
    f=HERE/name
    if verify:
        assert data==f.read_bytes(),name
    else:
        f.write_bytes(data)


def generate():
    labels=read(REG/"observed-actions.json.gz")
    index={s["id"]:{n["id"]:n for n in s["nodes"]} for s in read(REG/"sources.json.gz")}
    saved={q:{f["node"]:f for f in e["forecasts"]} for q,e in read(REG/"forecasts.json.gz").items()}
    cases=read(REG/"per-action.json.gz")
    chains={}
    for r in cases:
        q,target=r["id"],r["node"]
        path=[]
        j=target
        while j is not None:
            n=index[q][j]
            y=labels[q].get(str(j))
            if n["fs"] or y:
                path.append((j,n["fs"],y))
            j=n["parent"]
        path.reverse()
        assert path and path[-1][0]==target
        chains[q,target]=path
    used=set()
    scenes=[]
    proof=[]
    for tag,title,matches in SELECTION:
        eligible=[]
        for r in cases:
            q,i=r["id"],r["node"]
            view=saved[q][i]["by_type"][r["kind"]]
            steps=chains[q,i]
            if q not in used and len(steps)>1 and matches(r,view):
                # Prefer short, auditable chains, then fewer captioned addresses, then a fixed hash.
                key=(len(steps),sum(len(x)+int(bool(y)) for j,x,y in steps),
                     sha256((q+"|"+str(i)).encode()).digest())
                eligible.append((key,r))
        _,r=min(eligible,key=lambda v:v[0])
        q,i=r["id"],r["node"]
        used.add(q)
        steps=chains[q,i]
        addresses={}
        def alias(p):
            return addresses.setdefault(p,len(addresses)+1)
        events=[]
        for j,paths,y in steps:
            events.append({"node":j,"search":[alias(p) for p in paths],"action":[y[0],alias(y[1])] if y else None})
        trace=sha256(("R72-reg-interface|"+q).encode()).hexdigest()[:14]
        scenes.append(dict(tag=tag,title=title,trace=trace,events=events,type=r["kind"],
                           tie_order=[addresses[p] for p in sorted(addresses)]))
        records=[]
        for j,_,y in steps:
            entry=saved[q][j]
            modes={}
            for typ in TYPES:
                v=entry["by_type"][typ]["pred"]
                modes[typ]={m:[addresses[p] for p in v[m]] for m in MODES}
            records.append(dict(node=j,rankings=modes,sizes=entry["sizes"]))
        proof.append(dict(tag=tag,trace=trace,eligible_after_other_cases=len(eligible),states=records,
                          actual_at_selected_step=r["ranks"]))
    return scenes,proof


def main():
    verify="--verify" in sys.argv
    scenes,proof=generate()
    source=json.dumps(scenes,ensure_ascii=True,separators=(",",":"))
    html=(HERE/"template.html").read_text("utf8").replace("/*DATA*/[]",source).replace("/*APP*/",(HERE/"app.js").read_text("utf8"))
    store("register-memory.html",html.encode(),verify)
    store("cases.json",(json.dumps(scenes,sort_keys=True,indent=2)+"\n").encode(),verify)
    store("expected.json",(json.dumps(proof,sort_keys=True,separators=(",",":"))+"\n").encode(),verify)
    print([(s["tag"],len(s["events"]),s["type"],p["actual_at_selected_step"]) for s,p in zip(scenes,proof)])


if __name__=="__main__":
    main()
