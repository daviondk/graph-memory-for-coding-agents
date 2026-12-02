"""Project only completed ancestral events and make both tool-conditional predictions."""
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
R73=HERE.parent
sys.path.insert(0,str(R73/"position"))
from panel import R72, prepare, reference, read, save
sys.path.insert(0,str(R72/"leader"))
from policy import EMPTY,issue,transition
TYPES=("read","edit")


@lru_cache(maxsize=8192)
def aggregate(history):
    if not history:
        return {k:[] for k in ("world","full_vote","mean_vote")},[]
    history=tuple(tuple(row) for row in history)
    prepared=prepare([(len(row),row) for row in history])
    all_on=(1<<len(history))-1
    fixed=1<<(len(history)-1)
    original=reference(prepared,all_on)
    # Multiplication by two turns expected retention weights into integers.
    expected=[(bit,v*(2 if bit==fixed else 1),paths) for bit,v,paths in prepared]
    mean=reference(expected,all_on)
    mass=Counter()
    for optional in range(fixed):
        shortlist=reference(prepared,fixed|optional)[:3]
        for p in shortlist:
            mass[p]+=6//len(shortlist)
    world=sorted(original,key=lambda p:mass[p],reverse=True)
    return dict(world=world[:3],full_vote=original[:3],mean_vote=mean[:3]),sorted(original)


def emit(state):
    hist,mem,lru=state
    ranks,pool=aggregate(hist)
    orders={}
    for kind in TYPES:
        typed,promoted,_=issue(mem,kind)
        orders[kind]=dict(ranks,lru=list(lru[:3]),typed=typed,promoted=promoted)
    return dict(orders=orders,pool=pool,h=len(hist))


def advance(state,search,action):
    hist,mem,lru=state
    if search:
        assert len(search)==len(set(search))
        hist=(*hist,tuple(search))[-8:]
        lru=tuple(dict.fromkeys([*search,*lru]))[:9]
    if action:
        hist=(*hist,(action[1],))[-8:]
        lru=tuple(dict.fromkeys([action[1],*lru]))[:9]
    return hist,transition(mem,search,action),lru


START=((),EMPTY,())


def make():
    result={"moatless":[],"codestory":[]}
    labels=read(R73/"online/feedback.json.gz")
    for tree in read(R73/"online/trees.json.gz"):
        q=tree["id"]
        children={}
        for n in tree["nodes"]:
            children.setdefault(n["parent"],[]).append(n)
        def walk(parent,state):
            for n in children.get(parent,[]):
                pred=emit(state)
                result["moatless"].append(dict(id=q,node=n["id"],section=0,chain=None,**pred))
                nxt=advance(state,n["fs"],labels[q].get(str(n["id"])))
                walk(n["id"],nxt)
        walk(None,START)
    labels={q:{(j,i):(k,p) for j,i,k,p in ys} for q,ys in read(R72/"leader/actions.json.gz").items()}
    # The upstream alignment maps duplicate appearances of the same chain across logged sections.
    layout=read(R72/"leader/predictions.json.gz")["codestory"]
    for s in read(R72/"leader/sources.json.gz"):
        q=s["id"]
        chain={(v["section"],v["node"]):v["chain"] for v in layout[q]}
        for j,section in enumerate(s["sections"]):
            if not section["align"]:
                continue
            nodes={n["id"]:n for n in section["nodes"]}
            state=START
            for pos,i in enumerate(section["first"]):
                n=nodes[i]
                assert n["fully_observed"]
                if pos:
                    assert n["parent"]==section["first"][pos-1]
                    result["codestory"].append(dict(id=q,node=i,section=j,chain=chain[j,i],**emit(state)))
                state=advance(state,n["fs"],labels[q].get((j,i)))
    return result


if __name__=="__main__":
    verify="--verify" in sys.argv
    res=make()
    save(HERE/"predictions.json.gz",res,verify)
    save(HERE/"seal.json",{f:sha256((HERE/f).read_bytes()).hexdigest() for f in
                           ("PROTOCOL_RU.md","predict_reads.py","predictions.json.gz")},verify)
    print({k:len(v) for k,v in res.items()})
