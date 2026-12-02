"""Issue two hypothetical tool-specific orders; commit feedback only into the state of children."""
from concurrent.futures import ThreadPoolExecutor
import struct
import sys
from select_data import HERE,OLD,read,sha,store,select
sys.path.insert(0,str(OLD/"leader"))
from policy import EMPTY,issue,transition
sys.path.insert(0,str(OLD/"actions"))
from project import project

MODES=("adaptive","promoted","typed","global","prior")
KINDS=("read","edit")
SOURCES={"dev71":(OLD/"actions","observations.json.gz","closed-labels.json.gz"),
         "dev61":(OLD/"registers","sources.json.gz","observed-actions.json.gz"),
         "new":(HERE,"trees.json.gz","feedback.json.gz")}


def cell(mem,kind):
    return int(mem[4])*2+(kind=="edit")


def cast(state,mem,kind,prior):
    d,n=state
    g=sum(d)
    k=cell(mem,kind)
    a,b,_=issue(mem,kind)
    typed=d[k]*(n+1)+2*(g-1)>0
    return dict(typed=a,promoted=b,adaptive=a if typed else b,global_typed=g>1,
                adaptive_typed=typed,prior_typed=prior[k],cell=k)


def walk(src,feedback,prior):
    ns={n["id"]:n for n in src["nodes"]}
    assert len(ns)==len(src["nodes"])
    by={}
    for i,n in ns.items():
        by.setdefault(n["parent"],[]).append(i)
    assert len(by.get(None,[]))==1
    records={}
    def dfs(i,mem,state,cell_prev):
        d,n=state
        assert len(struct.pack("<4iI",*d,n))==20
        both={t:cast(state,mem,t,prior) for t in KINDS}
        records[i]=dict(node=i,parent=ns[i]["parent"],N=n,D=list(d),prior_cell_writes=list(cell_prev),
                        memory_refs=sum(map(len,mem[:3])),source_is_touch=bool(mem[4]),kinds=both)
        # Publication of the current target happens after issuing both hypotheses.
        label=feedback.get(str(i))
        if label:
            typ,p=label
            z=both[typ]; a,b=z["typed"],z["promoted"]
            delta=int(bool(a) and a[0]==p)-int(bool(b) and b[0]==p)
            if delta:
                k=z["cell"]
                d=tuple(d[j]+(delta if j==k else 0) for j in range(4))
                n+=1
                cell_prev=tuple(v+(j==k) for j,v in enumerate(cell_prev))
        newmem=transition(mem,ns[i]["fs"],label)
        for child in by.get(i,[]):
            dfs(child,newmem,(d,n),cell_prev)
    dfs(by[None][0],EMPTY,((0,0,0,0),0),(0,0,0,0))
    assert set(records)==set(ns)
    return [records[n["id"]] for n in src["nodes"]]


def load_panel(key):
    folder,s,l=SOURCES[key]
    return read(folder/s),read(folder/l)


def historical_prior():
    counts=[0]*4
    for panel in ("dev71","dev61"):
        sources,labels=load_panel(panel)
        for tree in sources:
            ys=labels[tree["id"]]
            for z in walk(tree,ys,[False]*4):
                pair=ys.get(str(z["node"]))
                if pair:
                    typ,p=pair
                    v=z["kinds"][typ];a,b=v["typed"],v["promoted"]
                    counts[v["cell"]]+=int(bool(a) and a[0]==p)-int(bool(b) and b[0]==p)
    return dict(difference_typed_minus_promoted=counts,choose_typed=[c>0 for c in counts])


def extract(v,verify):
    source,labels,status=[],{},{}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for obj,(s,y,ok) in zip(v["rows"],pool.map(project,v["rows"])):
            status[obj["id"]]=ok
            if s:
                for n in s["nodes"]:
                    n.pop("forecast_target",None)
                source.append(s)
                labels[s["id"]]=y
    store(HERE/"trees.json.gz",source,verify)
    store(HERE/"feedback.json.gz",labels,verify)
    store(HERE/"access.json",status,verify)


def main(fetch,verify):
    v=read(HERE/"roster.json.gz")
    assert select()==v
    prior=historical_prior()
    if fetch:
        extract(v,verify)
    store(HERE/"prior.json",prior,verify)
    predictions={}
    for key in SOURCES:
        trees,labels=load_panel(key)
        predictions[key]={t["id"]:walk(t,labels[t["id"]],prior["choose_typed"]) for t in trees}
    store(HERE/"predictions.json.gz",predictions,verify)
    pt=("PROTOCOL_RU.md","select_data.py","roster.json.gz","forecast_online.py","prior.json","trees.json.gz","feedback.json.gz","access.json","predictions.json.gz")
    seal={n:sha(HERE/n) for n in pt}
    store(HERE/"seal.json",seal,verify)
    print({k:(len(v),sum(map(len,v.values()))) for k,v in predictions.items()},seal["predictions.json.gz"])


if __name__=="__main__":
    main("--fetch" in sys.argv,"--verify" in sys.argv)
