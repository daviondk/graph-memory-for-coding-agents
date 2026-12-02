"""Select small witnessed cases from released address-only histories, then export offline replay."""
from itertools import chain
from math import lcm
from pathlib import Path
import json
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
sys.path.insert(0,str(HERE.parent/"slots"))
sys.path.insert(0,str(HERE.parent/"stream"))
from io72 import save
from evaluate import windows,prepare,reference
from engine import StreamMemory


def build():
    cases={}
    for w in windows():
        n=len(w["events"])
        if not 2<=n<=5 or sum(d for d,_ in w["events"])>40:
            continue
        es=w["events"]
        fixed=w["blocks"][-1]
        run=w["run"]
        raw=prepare(es)
        legal=[m for m in range(1<<n) if (m&fixed)==fixed]
        orders={m:reference(raw,m) for m in legal}
        ranks={}
        for mask,order in orders.items():
            for i,p in enumerate(order,1):
                ranks.setdefault(p,{})[i]=mask
        def keep(key,p,witness):
            metric=(n,sum(d for d,_ in es),w["session"],w["stop"],p)
            if key not in cases or metric<cases[key][0]:
                cases[key]=(metric,w,p,witness)
        if run=="2":
            for p,r in ranks.items():
                if 1 in r and 3 in r and 2 not in r:
                    keep("A skipped second place",p,r[3])
        if run=="3":
            for m,order in orders.items():
                naive=reference(raw,m,3)[:3]
                for p in order[:3]:
                    if p not in naive:
                        keep("A recovered recommendation",p,m)
        if run=="4" and n>=3:
            mem=StreamMemory(n,3)
            for _,ps in es:
                mem.append(ps)
            for j,(t,ids,entries) in enumerate(mem.rows):
                for p,until in entries:
                    if 0<=until<j and p in ranks:
                        keep("An expiring candidate",p,(1<<n)-1)
    assert len(cases)==3
    scenes=[]
    for title in ("A skipped second place","A recovered recommendation","An expiring candidate"):
        _,w,p,m=cases[title]
        es=w["events"]
        original=list(dict.fromkeys(chain.from_iterable(ps for _,ps in es)))
        ids={v:i+1 for i,v in enumerate(original)}
        rows=[[ids[v] for v in ps] for _,ps in es]
        mem=StreamMemory(len(rows),3)
        for ps in rows: mem.append(ps)
        lcm_weight=lcm(*(len(ps) for ps in rows))
        assert lcm_weight*len(rows)<2**52
        scenes.append(dict(title=title,run=w["run"],session=w["session"],task=w["task"],stop=w["stop"],
                           events=rows,weights=[lcm_weight//len(ps) for ps in rows],fixed=w["blocks"][-1],
                           file=ids[p],mask=m,deadlines=[ent for _,_,ent in mem.rows],
                           membership=mem.snapshot()["masks"], ids=original))
    return scenes


if __name__=="__main__":
    verify="--verify" in sys.argv
    scenes=build()
    save(HERE/"scenes.json",scenes,verify)
    html=(HERE/"template.html").read_text("utf8").replace("/*SCENES*/[]",json.dumps(scenes,separators=(",",":"))).replace(
        "/*APP*/",(HERE/"app.js").read_text("utf8"))
    path=HERE/"exact-position.html"
    if verify:
        assert path.read_bytes()==html.encode()
    else:
        path.write_bytes(html.encode())
    print([(s["title"],s["run"],s["events"],s["file"],s["fixed"],s["mask"]) for s in scenes])
