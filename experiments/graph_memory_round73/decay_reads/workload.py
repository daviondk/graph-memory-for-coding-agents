"""Reconstruct ancestral observations at exactly the archived graded action keys on four panels."""
from collections import defaultdict
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
R73=HERE.parent
OLD=R73.parent/"graph_memory_round72"
sys.path.insert(0,str(R73/"online"))
from select_data import read,store,sha

def append(hist,section,node,search,label):
    hs=list(hist)
    if search:hs.append(((section,node,"s"),tuple(search)))
    if label:hs.append(((section,node,"a"),(label[1],)))
    return tuple(hs[-8:])

def every():
    for wave in ("previous","external"):
        root=R73/("robust_read" if wave=="previous" else "robust_external")
        grades=read(root/"per-action.json.gz");official=read(root/"predictions.json.gz")
        if wave=="previous":
            sources={"moatless":read(R73/"online/trees.json.gz"),"codestory":read(OLD/"leader/sources.json.gz")}
            labels={"moatless":read(R73/"online/feedback.json.gz"),"codestory":read(OLD/"leader/actions.json.gz")}
        else:
            sources=read(root/"sources.json.gz");labels=read(root/"actions.json.gz")
        for panel,entries in sources.items():
            pos={(x["id"],x["section"],x["node"]):x for x in official[panel]}
            evaluated={(x["id"],x["section"],x["node"]):x for x in grades[panel]}
            assert len(evaluated)==len(grades[panel]);out={}
            def emit(q,j,i,hist,action):
                key=(q,j,i)
                if key not in evaluated:return
                obs=evaluated[key];ref=pos[key];assert action and action[0]==obs["kind"]
                target=action[1];t=action[0]
                assert len(hist)==ref["h"]
                assert sorted({f for _,r in hist for f in r})==ref["pool"]
                ranks=obs.get("ranks",obs.get("rank"))
                archived=ref["orders"][t].get("decay")
                if archived is not None:assert ranks["decay"]==(archived.index(target)+1 if target in archived else 0)
                out[key]=(hist,t,target,archived)
            for src in entries:
                q=src["id"];y=labels[panel][q]
                if panel=="moatless":
                    children=defaultdict(list)
                    for n in src["nodes"]:children[n["parent"]].append(n)
                    def walk(parent,hist):
                        for n in children[parent]:
                            i=n["id"];label=y.get(str(i));emit(q,0,i,hist,label)
                            walk(i,append(hist,0,i,n["fs"],label))
                    walk(None,())
                else:
                    ys={(j,i):(k,f) for j,i,k,f in y}
                    for j,sec in enumerate(src["sections"]):
                        if not sec["align"]:continue
                        ns={n["id"]:n for n in sec["nodes"]};hist=()
                        for n,i in enumerate(sec["first"]):
                            if n:emit(q,j,i,hist,ys.get((j,i)))
                            hist=append(hist,j,i,ns[i]["fs"],ys.get((j,i)))
            assert set(out)==set(evaluated)
            yield wave+"/"+panel,[(key,out[key]) for key in evaluated]
